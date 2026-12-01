"""
Clean PyPSA model of the Kassø e-methanol hub (base_10op data)
==============================================================

A straightforward PyPSA capacity-expansion + dispatch model built from the
input data of the SpineOpt case `paper_energy_2024_input_base_10op.xlsx`
(Giehl et al., Energy 333, 2025). All parameters are written out below; only
the hourly time series (solar availability, spot price) are read from
`base_10op_timeseries.csv`, which must sit next to this file.

Differences to the SpineOpt model (on purpose, to keep it simple):
  * one full-year optimisation (8760 h) instead of 12 rolling windows;
  * investment costs are annualised (capital recovery factor, WACC 8 %,
    each technology's own economic lifetime) instead of SpineOpt's
    "capex / (12 x lifetime)" charged once;
  * pure LP: no unit commitment for the methanol reactor (no on/off,
    minimum down time or on-cost), no electrolyzer minimum load;
  * methanol demand is a constant hourly load (methanol storage gives the
    flexibility) instead of a daily balance;
  * storages are cyclic (same level at the end of the year as at the start);
    no extra end-of-window methanol stock, no slack variables;
  * methanol storage sits directly on the methanol bus (SpineOpt's 0.99984
    connection efficiency is ignored).

Units: energy flows in MW / MWh (LHV), CO2 in t/h, water in kg/h, money in EUR.

Run:  python methanol_hub_base_10op.py            (HiGHS)
      python methanol_hub_base_10op.py gurobi     (Gurobi)
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

# --------------------------------------------------------------------------
# 1. General assumptions
# --------------------------------------------------------------------------
WACC = 0.08                       # weighted average cost of capital
HOURS = 8760


def annuity(capex, lifetime_years, wacc=WACC):
    """Annualised investment cost (EUR/year) of an up-front capex."""
    crf = wacc / (1 - (1 + wacc) ** -lifetime_years)
    return capex * crf


# --------------------------------------------------------------------------
# 2. Techno-economic parameters (from the base_10op input workbook)
#    Capex = SpineOpt unit_investment_cost x 12 windows x lifetime / unit size
#    FOM   = SpineOpt fom_cost [EUR/MW/h] x 8760
# --------------------------------------------------------------------------
# Solar PV (existing, not optimised)
PV_CAPACITY = 304.0               # MW

# Grid connection
GRID_CAPACITY = 1000.0            # MW, import and export
GRID_TARIFF = 11.70241286863271   # EUR/MWh on imports only

# Electrolyzer (capacity measured on electricity input)
EL_MAX = 52.0                     # MW_el
EL_CAPEX = 1_900_000              # EUR/MW_el
EL_LIFETIME = 25                  # years
EL_FOM = 4.34 * HOURS             # EUR/MW_el/year
EL_WATER = 1 / 0.00585            # kg water per MWh_el
EL_HEAT_PER_H2 = 1 / 1.76         # MWh heat per MWh H2
# Efficiency curve: 10 load segments (share of capacity) with their
# MARGINAL efficiency (MWh H2 per MWh_el within that load band)
EL_OPERATING_POINTS = np.array([
    0.130774, 0.2273546666666667, 0.3239353333333334, 0.4205160000000001,
    0.5170966666666668, 0.6136773333333334, 0.7102580000000001,
    0.8068386666666667, 0.9034193333333334, 1.0])
EL_SEGMENT_EFFICIENCY = np.array([
    0.7927536186445832, 0.7914589089340006, 0.7772824056300296,
    0.7508885215402584, 0.737691579495373, 0.737691579495373,
    0.7221333464650168, 0.7065751134346605, 0.7065751134346605,
    0.6797971180587615])

# CO2 vaporizer (capacity measured on CO2 throughput)
VAP_MAX = 100.0                   # t/h
VAP_CAPEX = 500_000               # EUR per t/h
VAP_LIFETIME = 20
VAP_POWER = 0.003529412           # MWh_el per t CO2

# Methanol reactor (capacity measured on raw methanol output)
REACTOR_MAX = 52.0                # MW raw methanol
REACTOR_CAPEX = 1.0               # EUR/MW (capex is booked with the distillation tower)
REACTOR_LIFETIME = 30
REACTOR_FOM = 4.45 * HOURS        # EUR/MW/year
REACTOR_H2_PER_RAW = 1.041666666666667   # MWh H2 per MWh raw methanol
REACTOR_H2_PER_CO2 = 5.173496722238861   # MWh H2 per t CO2
REACTOR_RAW_PER_HEAT = 4.32              # MWh raw methanol per MWh heat
REACTOR_RAMP = 0.5                # max change per hour, share of capacity

# Distillation tower (capacity measured on methanol output)
DIST_MAX = 52.0                   # MW methanol
DIST_CAPEX = 1_350_000            # EUR/MW methanol
DIST_LIFETIME = 30
DIST_RAW_PER_MEOH = 1.257861635220126    # MWh raw per MWh methanol
DIST_RAW_PER_STEAM = 17.27790174382867   # MWh raw per MWh steam

# Electric steam plant (capacity measured on electricity input)
STEAM_MAX = 100.0                 # MW_el
STEAM_CAPEX = 150_000             # EUR/MW_el
STEAM_LIFETIME = 20
STEAM_FOM = 0.1192922374429224 * HOURS   # EUR/MW_el/year
STEAM_EFFICIENCY = 1 / 0.99       # MWh steam per MWh_el, as in the input data (> 1!)
STEAM_WATER = 1 / 0.000724378     # kg water per MWh_el

# Hydrogen storage
H2ST_MAX = 5479.0                 # MWh
H2ST_CAPEX = 121_000              # EUR/MWh
H2ST_LIFETIME = 25
H2ST_LOSS = 0.0432641649191992    # share of content lost per hour, as in the input data
H2ST_DISCHARGE_EFF = 0.88

# Methanol storage
MEOHST_MAX = 2640.0               # MWh
MEOHST_CAPEX = 139.5868230948171  # EUR/MWh
MEOHST_LIFETIME = 25

# Commodities and demand
WATER_PRICE = 0.001486595174262735   # EUR/kg
CO2_PRICE = 26.81                    # EUR/t
DH_PRICE = 18.57908847184987         # EUR/MWh heat sold to district heating
DH_CAPACITY = 1000.0                 # MW heat
METHANOL_DEMAND = 20.1928            # MW (LHV), constant

# --------------------------------------------------------------------------
# 3. Time series
# --------------------------------------------------------------------------
ts = pd.read_csv(Path(__file__).with_name("base_10op_timeseries.csv"),
                 index_col="snapshot", parse_dates=True)

# --------------------------------------------------------------------------
# 4. Network
# --------------------------------------------------------------------------
n = pypsa.Network()
n.set_snapshots(ts.index)

for bus, unit in [("power", "MW"), ("h2", "MW"), ("heat", "MW"), ("steam", "MW"),
                  ("raw_methanol", "MW"), ("methanol", "MW"), ("co2", "t/h"),
                  ("co2_vaporized", "t/h"), ("water", "kg/h"), ("h2_storage", "MWh")]:
    n.add("Bus", bus, unit=unit)

# Electricity: existing solar, grid import and export
n.add("Generator", "solar", bus="power", p_nom=PV_CAPACITY, p_max_pu=ts.solar_cf)
n.add("Generator", "grid_import", bus="power", p_nom=GRID_CAPACITY,
      marginal_cost=ts.spot_price + GRID_TARIFF)
n.add("Generator", "grid_export", bus="power", p_nom=GRID_CAPACITY,
      p_min_pu=-1, p_max_pu=0, marginal_cost=ts.spot_price)  # negative output = sale

# Purchased inputs and heat sales
n.add("Generator", "water_supply", bus="water", p_nom=1e6, marginal_cost=WATER_PRICE)
n.add("Generator", "co2_supply", bus="co2", p_nom=1e3, marginal_cost=CO2_PRICE)
n.add("Generator", "district_heating", bus="heat", p_nom=DH_CAPACITY,
      p_min_pu=-1, p_max_pu=0, marginal_cost=DH_PRICE)       # negative output = sale

# Electrolyzer: one link per load segment; their sizes are tied together below
seg_width = np.diff(np.r_[0.0, EL_OPERATING_POINTS])
el_capital_cost = annuity(EL_CAPEX, EL_LIFETIME) + EL_FOM
el_segments = []
for k, (width, eta) in enumerate(zip(seg_width, EL_SEGMENT_EFFICIENCY)):
    name = f"electrolyzer_seg{k}"
    el_segments.append(name)
    n.add("Link", name, bus0="power", bus1="h2", bus2="heat", bus3="water",
          efficiency=eta,
          efficiency2=eta * EL_HEAT_PER_H2,
          efficiency3=-EL_WATER,
          p_nom_extendable=True, p_nom_max=width * EL_MAX,
          capital_cost=el_capital_cost)

# CO2 vaporizer: liquid CO2 -> vaporized CO2, uses a little electricity
n.add("Link", "co2_vaporizer", bus0="co2", bus1="co2_vaporized", bus2="power",
      efficiency=1.0, efficiency2=-VAP_POWER,
      p_nom_extendable=True, p_nom_max=VAP_MAX,
      capital_cost=annuity(VAP_CAPEX, VAP_LIFETIME))

# Methanol reactor: H2 + CO2 -> raw methanol + heat (bus0 = H2 input)
n.add("Link", "methanol_reactor", bus0="h2", bus1="raw_methanol",
      bus2="co2_vaporized", bus3="heat",
      efficiency=1 / REACTOR_H2_PER_RAW,
      efficiency2=-1 / REACTOR_H2_PER_CO2,
      efficiency3=1 / REACTOR_H2_PER_RAW / REACTOR_RAW_PER_HEAT,
      p_nom_extendable=True, p_nom_max=REACTOR_MAX * REACTOR_H2_PER_RAW,
      capital_cost=(annuity(REACTOR_CAPEX, REACTOR_LIFETIME) + REACTOR_FOM) / REACTOR_H2_PER_RAW,
      ramp_limit_up=REACTOR_RAMP, ramp_limit_down=REACTOR_RAMP)

# Distillation: raw methanol + steam -> methanol (bus0 = raw methanol input)
n.add("Link", "distillation", bus0="raw_methanol", bus1="methanol", bus2="steam",
      efficiency=1 / DIST_RAW_PER_MEOH,
      efficiency2=-1 / DIST_RAW_PER_STEAM,
      p_nom_extendable=True, p_nom_max=DIST_MAX * DIST_RAW_PER_MEOH,
      capital_cost=annuity(DIST_CAPEX, DIST_LIFETIME) / DIST_RAW_PER_MEOH)

# Electric steam plant: electricity + water -> steam
n.add("Link", "steam_plant", bus0="power", bus1="steam", bus2="water",
      efficiency=STEAM_EFFICIENCY, efficiency2=-STEAM_WATER,
      p_nom_extendable=True, p_nom_max=STEAM_MAX,
      capital_cost=annuity(STEAM_CAPEX, STEAM_LIFETIME) + STEAM_FOM)

# Hydrogen storage: own bus with a charge and a discharge link
n.add("Store", "h2_storage", bus="h2_storage",
      e_nom_extendable=True, e_nom_max=H2ST_MAX, e_cyclic=True,
      standing_loss=H2ST_LOSS,
      capital_cost=annuity(H2ST_CAPEX, H2ST_LIFETIME))
n.add("Link", "h2_storage_charge", bus0="h2", bus1="h2_storage", p_nom=1000)
n.add("Link", "h2_storage_discharge", bus0="h2_storage", bus1="h2",
      efficiency=H2ST_DISCHARGE_EFF, p_nom=1000)

# Methanol storage and demand
n.add("Store", "methanol_storage", bus="methanol",
      e_nom_extendable=True, e_nom_max=MEOHST_MAX, e_cyclic=True,
      capital_cost=annuity(MEOHST_CAPEX, MEOHST_LIFETIME))
n.add("Load", "methanol_demand", bus="methanol", p_set=METHANOL_DEMAND)


# --------------------------------------------------------------------------
# 5. Extra constraint: the electrolyzer segments form ONE electrolyzer.
#    Segment k always has the size seg_width[k] / seg_width[0] x segment 0.
#    (Efficiency falls with load, so the LP fills the segments in order.)
# --------------------------------------------------------------------------
def tie_electrolyzer_segments(n, snapshots):
    p_nom = n.model["Link-p_nom"]
    first = el_segments[0]
    for k, name in enumerate(el_segments[1:], start=1):
        lhs = (p_nom.loc[[name]].assign_coords(name=[first])
               - seg_width[k] / seg_width[0] * p_nom.loc[[first]])
        n.model.add_constraints(lhs == 0, name=f"electrolyzer_segment_{k}")


# --------------------------------------------------------------------------
# 6. Solve
# --------------------------------------------------------------------------
if __name__ == "__main__":
    solver = sys.argv[1] if len(sys.argv) > 1 else "gurobi"
    status, condition = n.optimize(solver_name=solver,
                                   extra_functionality=tie_electrolyzer_segments)
    print(f"\nStatus: {status} ({condition})")

    # ---- results ----------------------------------------------------------
    capacities = pd.Series({
        "electrolyzer [MW_el]": n.links.loc[el_segments, "p_nom_opt"].sum(),
        "co2_vaporizer [t/h]": n.links.p_nom_opt["co2_vaporizer"],
        "methanol_reactor [MW raw]": n.links.p_nom_opt["methanol_reactor"] / REACTOR_H2_PER_RAW,
        "distillation [MW methanol]": n.links.p_nom_opt["distillation"] / DIST_RAW_PER_MEOH,
        "steam_plant [MW_el]": n.links.p_nom_opt["steam_plant"],
        "h2_storage [MWh]": n.stores.e_nom_opt["h2_storage"],
        "methanol_storage [MWh]": n.stores.e_nom_opt["methanol_storage"],
    })
    print("\nOptimal capacities\n", capacities.round(2).to_string(), sep="")

    w = n.snapshot_weightings.generators
    imp = (n.generators_t.p["grid_import"] * w).sum()
    exp = -(n.generators_t.p["grid_export"] * w).sum()
    heat = -(n.generators_t.p["district_heating"] * w).sum()
    meoh_mwh = METHANOL_DEMAND * HOURS
    print(f"\nGrid import {imp:,.0f} MWh, grid export {exp:,.0f} MWh, "
          f"heat sold {heat:,.0f} MWh, methanol {meoh_mwh:,.0f} MWh")

    # Annual system cost = objective (annualised capex + FOM + running costs - revenues).
    # Simple levelised cost of methanol: add the existing PV plant's annuity and FOM
    # (560 kEUR/MW, 35 years, 11,300 EUR/MW/a, as in the paper's LCOM) and divide by
    # the methanol produced (LHV 19.9 GJ/t). This is NOT the paper's LCOM method.
    pv_annual = annuity(560_000 * PV_CAPACITY, 35) + 11_300 * PV_CAPACITY
    methanol_t = meoh_mwh * 3.6 / 19.9
    print(f"\nAnnual system cost (objective): {n.objective:,.0f} EUR/year")
    print(f"Simple LCOM incl. PV costs:     {(n.objective + pv_annual) / methanol_t:,.2f} EUR/t "
          f"({methanol_t:,.0f} t/year)")
