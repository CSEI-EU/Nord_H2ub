# PyPSA replica of base_10op (paper_energy_2024) with ANNUITY investment costs
# ----------------------------------------------------------------------
# Identical to replica_base_10op.py (12 rolling windows of 730 hours, reactor fixed
# at 52 MW with on/off, 48 h minimum down time and on-cost, 48 h methanol stock at
# window ends, slack generators, daily demand blocks, SpineOpt's storage formulas)
# with ONE change: the investment cost.
#
#   replica:  capex / (12 x lifetime), charged ONCE in the window the unit is bought
#   here:     annuity (8 %, the unit's own lifetime) x 730/8760, charged in EVERY window
#             on all capacity built so far  ->  12 windows = one full annuity per year
#
# Capex per MW = SpineOpt unit_investment_cost x 12 x lifetime / unit size, so the
# input data is exactly the replica's. Lifetimes and WACC as in
# replica_base_10op_adjusted.py, so the two files differ only in the other rules.
#
# Needs base_10op_timeseries.csv (solar availability, spot price, reactor on-cost)
# in the same folder as this script.
#
# Units: MW / MWh, CO2 in t/h, water in kg/h, money in EUR.

from pathlib import Path

import numpy as np
import pandas as pd
import pypsa

# =====================================================================
# 1. Settings
# =====================================================================
SOLVER = "gurobi"
SOLVER_OPTIONS = {"MIPGap": 1e-10, "TimeLimit": 3000}   # as in the SpineOpt run
# for HiGHS use: SOLVER = "highs"; SOLVER_OPTIONS = {"mip_rel_gap": 1e-10, "time_limit": 3000}

WINDOW = 730          # hours per rolling window (12 windows per year)
DAY = 24              # demand is balanced per 24-hour block
BIG = 1e6             # size of "unlimited" sources, sinks and buffers
SLACK_PENALTY = 1e8   # EUR/MWh, SpineOpt's node_slack_penalty
HOURS = 8760
SHARE = WINDOW / HOURS   # each window pays this share of the yearly annuity
WACC = 0.08


def annuity(capex, lifetime):
    """Yearly cost of an up-front capex (EUR per year)."""
    return capex * WACC / (1 - (1 + WACC) ** -lifetime)

# =====================================================================
# 2. Input data (paper_energy_2024_input_base_10op.xlsx)
#    Costs are in SpineOpt's convention: investment cost per WHOLE unit,
#    charged once when bought; fixed O&M (fom) in EUR per MW per hour.
# =====================================================================
# solar (existing) and grid
PV_CAPACITY = 304
GRID_CAPACITY = 1000
GRID_TARIFF = 11.70241286863271           # EUR/MWh, on imports
HEAT_PRICE = 18.57908847184987            # EUR/MWh heat sold
WATER_PRICE = 0.001486595174262735        # EUR/kg
CO2_PRICE = 26.81                         # EUR/t

# electrolyzer: unit = 52 MW electricity input
EL_UNIT = 52
EL_COST = 329333.3333333333               # EUR per unit  1.9 M€/MW × 52 MW ÷ (12 × 25 years) = €329,333
EL_LIFETIME = 25
EL_CAPEX = EL_COST * 12 * EL_LIFETIME / EL_UNIT          # 1,900,000 EUR/MW electricity input
EL_FOM = 4.34                             # EUR/MW/h
EL_POWER_PER_WATER = 0.00585              # MWh electricity per kg water
EL_H2_PER_HEAT = 1.76                     # MWh H2 per MWh heat
EL_POINTS = np.array([0.130774, 0.2273546666666667, 0.3239353333333334,
                      0.4205160000000001, 0.5170966666666668, 0.6136773333333334,
                      0.7102580000000001, 0.8068386666666667, 0.9034193333333334, 1.0])
EL_EFF = np.array([0.7927536186445832, 0.7914589089340006, 0.7772824056300296,
                   0.7508885215402584, 0.737691579495373, 0.737691579495373,
                   0.7221333464650168, 0.7065751134346605, 0.7065751134346605,
                   0.6797971180587615])   # marginal efficiency of each load band
EL_WIDTH = np.diff(np.r_[0.0, EL_POINTS])

# CO2 vaporizer: unit = 100 t/h
VAP_UNIT = 100                            # t/h
VAP_COST = 208333.3333333333              # per unit
VAP_LIFETIME = 20
VAP_CAPEX = VAP_COST * 12 * VAP_LIFETIME / VAP_UNIT      # 500,000 EUR per t/h
VAP_POWER_PER_CO2 = 0.003529412           # MWh electricity per t CO2

# methanol reactor: 52 MW raw methanol, on/off, fixed at full size
REACTOR_UNIT = 52
REACTOR_COST = 0.1444444444444445               # EUR per unit
REACTOR_LIFETIME = 30
REACTOR_CAPEX = REACTOR_COST * 12 * REACTOR_LIFETIME / REACTOR_UNIT   # 1 EUR/MW raw methanol
REACTOR_FOM = 4.45                              # EUR/MW/h
REACTOR_H2_PER_RAW = 1.041666666666667          # 1/0.96: 1 MWh of raw methanol needs 1.0417 MWh of H2
REACTOR_H2_PER_CO2 = 5.173496722238861          # 5.17 MWh of H2 per 1 tonne of CO2
REACTOR_RAW_PER_HEAT = 4.32                     # 4.32 MWh of raw methanol per 1 MWh of heat

# distillation tower: unit = 52 MW methanol output
DIST_UNIT = 52
DIST_COST = 195000                              # EUR per unit
DIST_LIFETIME = 30
DIST_CAPEX = DIST_COST * 12 * DIST_LIFETIME / DIST_UNIT  # 1,350,000 EUR/MW methanol
DIST_RAW_PER_MEOH = 1.257861635220126           # 1.258 MWh of raw methanol becomes 1 MWh of pure methanol
DIST_RAW_PER_STEAM = 17.27790174382867          # 1 MWh of steam per 17.28 MWh of raw methanol.

# electric steam plant: unit = 100 MW electricity input
STEAM_UNIT = 100
STEAM_COST = 62500                        # EUR per unit
STEAM_LIFETIME = 20
STEAM_CAPEX = STEAM_COST * 12 * STEAM_LIFETIME / STEAM_UNIT   # 150,000 EUR/MW electricity input
STEAM_FOM = 0.1192922374429224            # EUR/MW/h
STEAM_POWER_PER_STEAM = 0.99              # 0.99 MWh of electricity per MWh of steam,
                                          # so 1 MWh of electricity gives 1.0101 MWh of steam. 
                                          # That's an efficiency above 100 %. 
                                          # It comes from how SpineOpt's fix_ratio is defined
STEAM_POWER_PER_WATER = 0.000724378       # MWh electricity per kg water

# storages: one unit each
H2ST_UNIT = 5479                          # MWh
H2ST_COST = 2209863.333333333
H2ST_LIFETIME = 25
H2ST_CAPEX = H2ST_COST * 12 * H2ST_LIFETIME / H2ST_UNIT  # 121,000 EUR/MWh
H2ST_LOSS = 0.0432641649191992            # share lost per hour
H2ST_OUT_EFF = 0.88
MEOHST_UNIT = 2640                        # MWh
MEOHST_COST = 1228.36404243439
MEOHST_LIFETIME = 25
MEOHST_CAPEX = MEOHST_COST * 12 * MEOHST_LIFETIME / MEOHST_UNIT   # 139.59 EUR/MWh
MEOHST_EFF = 0.99984                      # in and out

# methanol demand and the stock rule
METHANOL_DEMAND = 20.1928                 # MW
METHANOL_STOCK = 969.2543999999999        # MWh at the end of every window (48 h of demand)
FIRST_STOCK_TIME = "2019-01-31 09:00"     # before this hour SpineOpt has no lower bound on the stock

# for the LCOM only: the existing PV plant (paper's Table 1, 20 years as in the paper)
PV_CAPEX = 560_000                        # EUR/MW
PV_FOM_YEAR = 11_300                      # EUR/MW/year
PV_LIFETIME = 20
METHANOL_LHV = 19.9 / 3.6                 # MWh per tonne

# =====================================================================
# 3. Time series
# =====================================================================
ts = pd.read_csv(Path(__file__).parent / "base_10op_timeseries.csv",
                 index_col="snapshot", parse_dates=True)
snapshots = ts.index
windows = [snapshots[i:i + WINDOW] for i in range(0, len(snapshots), WINDOW)]

# =====================================================================
# 4. Network: one bus per SpineOpt node
# =====================================================================
n = pypsa.Network()
n.set_snapshots(snapshots)

for bus in ["power", "power_wholesale", "h2", "h2_st", "h2_st_store", "heat", "dh",
            "water", "co2", "vaporized_co2", "raw_ch3oh", "ch3oh", "ch3oh_st",
            "ch3oh_demand", "steam"]:
    n.add("Bus", bus)

# nodes without balance in SpineOpt: unlimited free source / sink
for bus in ["co2", "water", "dh", "power_wholesale"]:
    n.add("Generator", f"free_{bus}", bus=bus, p_nom=BIG, p_min_pu=-1, p_max_pu=1)

# SpineOpt's slack variables on balanced nodes (stay at zero in base_10op)
for bus in ["power", "h2", "vaporized_co2", "h2_st", "ch3oh_st", "ch3oh",
            "raw_ch3oh", "steam", "ch3oh_demand"]:
    n.add("Generator", f"slack_up_{bus}", bus=bus, p_nom=BIG, marginal_cost=SLACK_PENALTY)
    n.add("Generator", f"slack_down_{bus}", bus=bus, p_nom=BIG,
          p_min_pu=-1, p_max_pu=0, marginal_cost=-SLACK_PENALTY)

# solar
n.add("Generator", "solar_plant", bus="power", p_nom=PV_CAPACITY, p_max_pu=ts["solar_cf"])

# ---- connections (one link per direction) ----
n.add("Link", "grid_import", bus0="power_wholesale", bus1="power", p_nom=GRID_CAPACITY,
      marginal_cost=ts["spot_price"] + GRID_TARIFF)
n.add("Link", "grid_export", bus0="power", bus1="power_wholesale", p_nom=GRID_CAPACITY,
      marginal_cost=-ts["spot_price"])
n.add("Link", "h2_st_in", bus0="h2", bus1="h2_st", p_nom=1000)
n.add("Link", "h2_st_out", bus0="h2_st", bus1="h2", efficiency=H2ST_OUT_EFF, p_nom=1000)
n.add("Link", "ch3oh_st_in", bus0="ch3oh", bus1="ch3oh_st", efficiency=MEOHST_EFF, p_nom=1000)
n.add("Link", "ch3oh_st_out", bus0="ch3oh_st", bus1="ch3oh", efficiency=MEOHST_EFF, p_nom=1000)
n.add("Link", "district_heating", bus0="heat", bus1="dh", p_nom=1000, marginal_cost=-HEAT_PRICE)
n.add("Link", "ch3oh_delivery", bus0="ch3oh", bus1="ch3oh_demand", p_nom=1000)

# ---- units ----
# capital_cost per MW (PyPSA capacity, bus0 for links) and per window:
#   annuity part = annuity(capex, lifetime) x 730/8760     <- the only change to the replica
#   fom part     = fom x 730 h                              (same as the replica)
# Both are paid in every window on all capacity built so far.
annuity_part = {}   # EUR per MW (or MWh) per window
fom_part = {}

# electrolyzer: one link per load band, sizes tied together (section 5)
el_bands = [f"electrolyzer_{i}" for i in range(10)]
for i in range(10):
    annuity_part[el_bands[i]] = annuity(EL_CAPEX, EL_LIFETIME) * SHARE
    fom_part[el_bands[i]] = EL_FOM * WINDOW
    n.add("Link", el_bands[i], bus0="power", bus1="h2", bus2="heat", bus3="water",
          efficiency=EL_EFF[i],
          efficiency2=EL_EFF[i] / EL_H2_PER_HEAT,
          efficiency3=-1 / EL_POWER_PER_WATER,
          marginal_cost=WATER_PRICE / EL_POWER_PER_WATER,
          p_nom_extendable=True, p_nom_max=EL_WIDTH[i] * EL_UNIT,
          capital_cost=annuity_part[el_bands[i]] + fom_part[el_bands[i]])

annuity_part["co2_vaporizer"] = annuity(VAP_CAPEX, VAP_LIFETIME) * SHARE
fom_part["co2_vaporizer"] = 0.0
n.add("Link", "co2_vaporizer", bus0="co2", bus1="vaporized_co2", bus2="power",
      efficiency=1, efficiency2=-VAP_POWER_PER_CO2,
      marginal_cost=CO2_PRICE,
      p_nom_extendable=True, p_nom_max=VAP_UNIT,
      capital_cost=annuity_part["co2_vaporizer"])

n.add("Link", "ch3oh_reactor", bus0="h2", bus1="raw_ch3oh", bus2="vaporized_co2", bus3="heat",
      efficiency=1 / REACTOR_H2_PER_RAW,
      efficiency2=-1 / REACTOR_H2_PER_CO2,
      efficiency3=1 / REACTOR_H2_PER_RAW / REACTOR_RAW_PER_HEAT,
      p_nom=REACTOR_UNIT * REACTOR_H2_PER_RAW,
      committable=True, min_down_time=48, up_time_before=1, down_time_before=0,
      ramp_limit_up=0.5, ramp_limit_down=0.5,
      ramp_limit_start_up=0.5, ramp_limit_shut_down=0.5,
      stand_by_cost=ts["spot_price"])

# distillation: PyPSA capacity is measured on its raw methanol input
annuity_part["dist_tower"] = annuity(DIST_CAPEX, DIST_LIFETIME) * SHARE / DIST_RAW_PER_MEOH
fom_part["dist_tower"] = 0.0
n.add("Link", "dist_tower", bus0="raw_ch3oh", bus1="ch3oh", bus2="steam",
      efficiency=1 / DIST_RAW_PER_MEOH,
      efficiency2=-1 / DIST_RAW_PER_STEAM,
      p_nom_extendable=True, p_nom_max=DIST_UNIT * DIST_RAW_PER_MEOH,
      capital_cost=annuity_part["dist_tower"])

annuity_part["steam_plant"] = annuity(STEAM_CAPEX, STEAM_LIFETIME) * SHARE
fom_part["steam_plant"] = STEAM_FOM * WINDOW
n.add("Link", "steam_plant", bus0="power", bus1="steam", bus2="water",
      efficiency=1 / STEAM_POWER_PER_STEAM,
      efficiency2=-1 / STEAM_POWER_PER_WATER,
      marginal_cost=WATER_PRICE / STEAM_POWER_PER_WATER,
      p_nom_extendable=True, p_nom_max=STEAM_UNIT,
      capital_cost=annuity_part["steam_plant"] + fom_part["steam_plant"])

# the reactor has a fixed size (not optimised): its annuity is a constant, used in the report
REACTOR_ANNUITY_WINDOW = annuity(REACTOR_CAPEX * REACTOR_UNIT, REACTOR_LIFETIME) * SHARE

# ---- storages ----
# H2 storage with SpineOpt's loss formula: the store sits behind two links that scale
# the flows by 1/(1+loss) and (1+loss), and loses loss/(1+loss) per hour
n.add("Link", "h2_st_loss_in", bus0="h2_st", bus1="h2_st_store",
      efficiency=1 / (1 + H2ST_LOSS), p_nom=BIG)
n.add("Link", "h2_st_loss_out", bus0="h2_st_store", bus1="h2_st",
      efficiency=1 + H2ST_LOSS, p_nom=BIG)
annuity_part["h2_st"] = annuity(H2ST_CAPEX, H2ST_LIFETIME) * SHARE
fom_part["h2_st"] = 0.0
n.add("Store", "h2_st", bus="h2_st_store", e_nom_extendable=True, e_nom_max=H2ST_UNIT,
      standing_loss=H2ST_LOSS / (1 + H2ST_LOSS), capital_cost=annuity_part["h2_st"])

# methanol storage: no lower bound before the first stock rule (as in SpineOpt)
no_bound = pd.Series(0.0, index=snapshots)
no_bound[snapshots < FIRST_STOCK_TIME] = -1000.0
annuity_part["ch3oh_st"] = annuity(MEOHST_CAPEX, MEOHST_LIFETIME) * SHARE
fom_part["ch3oh_st"] = 0.0
n.add("Store", "ch3oh_st", bus="ch3oh_st", e_nom_extendable=True, e_nom_max=MEOHST_UNIT,
      e_min_pu=no_bound, capital_cost=annuity_part["ch3oh_st"])

# ---- methanol demand, balanced per 24 h block ----
# blocks restart at every window start (730 h = 30 x 24 h + one 10 h block); a buffer
# that must be empty at the end of every block makes each block's delivery = its demand
block_end = pd.Series(1.0, index=snapshots)
for w in windows:
    for i in range(DAY - 1, len(w), DAY):
        block_end[w[i]] = 0.0
    block_end[w[-1]] = 0.0
n.add("Load", "methanol_demand", bus="ch3oh_demand", p_set=METHANOL_DEMAND)
n.add("Store", "demand_buffer", bus="ch3oh_demand", e_nom=BIG,
      e_min_pu=-block_end, e_max_pu=block_end)

# links with only two buses get an unused efficiency2/3 of NaN; set it to 1 to keep PyPSA quiet
n.links[["efficiency2", "efficiency3"]] = n.links[["efficiency2", "efficiency3"]].fillna(1.0)


# =====================================================================
# 5. Extra rules added to every window
# =====================================================================
def extra_rules(n, sns):
    m = n.model
    # the 10 electrolyzer bands are one electrolyzer: fixed size ratios
    size = m["Link-p_nom"]
    band0 = size.loc[["electrolyzer_0"]]
    for i in range(1, 10):
        band_i = size.loc[[f"electrolyzer_{i}"]].assign_coords(name=["electrolyzer_0"])
        m.add_constraints(band_i == EL_WIDTH[i] / EL_WIDTH[0] * band0, name=f"el_band_{i}")
    # keep 48 h of methanol in stock at the end of every window
    e = m["Store-e"]
    m.add_constraints(e.sel(name="ch3oh_st", snapshot=[sns[-1]]) >= METHANOL_STOCK,
                      name="methanol_stock")


# =====================================================================
# 6. Solve the 12 windows one after another
# =====================================================================
def link_cost(name, window):
    """Variable cost of one link over a window."""
    if name in n.links_t.marginal_cost:
        price = n.links_t.marginal_cost[name].loc[window]
    else:
        price = n.links.marginal_cost[name]
    return (price * n.links_t.p0[name].loc[window]).sum()


ext_links = [name for name in n.links.index if n.links.p_nom_extendable[name]]
ext_stores = [name for name in n.stores.index if n.stores.e_nom_extendable[name]]
rows = []

for k, w in enumerate(windows, start=1):
    status, condition = n.optimize(snapshots=w, solver_name=SOLVER,
                                   solver_options=SOLVER_OPTIONS,
                                   extra_functionality=extra_rules,
                                   io_api="direct",                  # hand the model straight to the solver (fast)
                                   include_objective_constant=False)
    assert status == "ok", condition

    size = pd.concat([n.links.p_nom_opt[ext_links], n.stores.e_nom_opt[ext_stores]])

    # ---- this window's costs ----
    capacity = sum(annuity_part[name] * size[name] for name in size.index) + REACTOR_ANNUITY_WINDOW
    fom = (sum(fom_part[name] * size[name] for name in size.index)
           + REACTOR_FOM * REACTOR_UNIT * len(w))
    variable = sum(link_cost(name, w) for name in n.links.index)
    variable += sum((n.generators.marginal_cost[g] * n.generators_t.p[g].loc[w]).sum()
                    for g in n.generators.index if not g.startswith("slack"))
    slack = sum((n.generators.marginal_cost[g] * n.generators_t.p[g].loc[w]).sum()
                for g in n.generators.index if g.startswith("slack"))
    reactor_on = (ts["spot_price"].loc[w] * n.links_t.status["ch3oh_reactor"].loc[w]).sum()
    total = capacity + fom + variable + slack + reactor_on

    rows.append({"window": k, "capacity": capacity, "fom": fom, "variable": variable,
                 "reactor_on": reactor_on, "slack": slack, "total": total})
    print(f"window {k:2d}: {total:14,.2f} EUR")

    # ---- carry storage levels and built capacity into the next window ----
    n.stores.e_initial = n.stores_t.e.loc[w[-1]]
    n.links.loc[ext_links, "p_nom_min"] = n.links.loc[ext_links, "p_nom_opt"]
    n.stores.loc[ext_stores, "e_nom_min"] = n.stores.loc[ext_stores, "e_nom_opt"]

# =====================================================================
# 7. Results
# =====================================================================
costs = pd.DataFrame(rows).set_index("window")
print("\nCost per window [EUR]")
print(costs.round(2).to_string())

sizes = pd.Series({
    "electrolyzer [MW el]": n.links.p_nom_opt[el_bands].sum(),
    "co2_vaporizer [t/h]": n.links.p_nom_opt["co2_vaporizer"],
    "ch3oh_reactor [MW raw]": REACTOR_UNIT,
    "dist_tower [MW methanol]": n.links.p_nom_opt["dist_tower"] / DIST_RAW_PER_MEOH,
    "steam_plant [MW el]": n.links.p_nom_opt["steam_plant"],
    "h2_st [MWh]": n.stores.e_nom_opt["h2_st"],
    "ch3oh_st [MWh]": n.stores.e_nom_opt["ch3oh_st"],
})
print("\nSizes built")
print(sizes.round(2).to_string())
print("Replica (SpineOpt investment rule): electrolyzer 43.06, co2_vaporizer 6.18, "
      "dist_tower 24.39, steam_plant 1.76, h2_st 0, ch3oh_st 1711.17")

# ---- LCOM ----
# Capacity added after window 1 pays its annuity and fom only from that window on,
# so the year cost holds less than one full year of it. For the LCOM, charge the
# final sizes for the whole year (the last window's capacity and fom x 12 windows).
year_cost = costs.total.sum()
full_year = (len(costs) * costs.capacity.iloc[-1] + len(costs) * costs.fom.iloc[-1]
             + costs[["variable", "reactor_on", "slack"]].sum().sum())
print(f"\nYear cost (plant, without PV):             {year_cost:,.2f} EUR")
print(f"... with final sizes charged all year:      {full_year:,.2f} EUR "
      f"(+{full_year - year_cost:,.2f})")

methanol_t = n.links_t.p0["ch3oh_delivery"].sum() / METHANOL_LHV
pv_cost = (annuity(PV_CAPEX, PV_LIFETIME) + PV_FOM_YEAR) * PV_CAPACITY
export_revenue = (ts["spot_price"] * n.links_t.p0["grid_export"]).sum()
lcom = (full_year + pv_cost) / methanol_t
print(f"Methanol delivered: {methanol_t:,.1f} t")
print(f"LCOM with PV cost and PV revenue:    {lcom:,.2f} EUR/t")
print(f"LCOM with PV cost, no PV revenue:    {lcom + export_revenue / methanol_t:,.2f} EUR/t")
print(f"LCOM without PV cost:                {full_year / methanol_t:,.2f} EUR/t")

# ---- reactor operation ----
on = n.links_t.status["ch3oh_reactor"]
raw = -n.links_t.p1["ch3oh_reactor"]
print(f"\nReactor output: max {raw.max():.2f} MW, mean {raw.mean():.2f} MW raw methanol; "
      f"off {int((on == 0).sum())} hours")

costs.to_csv(Path(__file__).parent / "replica_base_10op_annuity_costs.csv")
