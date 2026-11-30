# Adjusted PyPSA model of the base_10op case - STAGE 1: investment
# ----------------------------------------------------------------------
# Same network as replica_base_10op_adjusted.py, but solved as ONE LP over the
# whole year (perfect foresight) to choose the sizes of all units and storages:
#   - investment cost: full annuity (8 %, own lifetime) + one year of fixed O&M
#   - storages cyclic: level on 31 Dec = level on 1 Jan (chosen by the model)
#   - methanol demand balanced in the same 24 h blocks as in the rolling windows
# The sizes are saved to stage1_sizes.csv; run
# replica_base_10op_adjusted_stage2.py afterwards to operate the plant in 12
# rolling windows with these sizes.
#
# Needs base_10op_timeseries.csv (solar availability, spot price) in the same
# folder as this script.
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
SOLVER_OPTIONS = {}
# for HiGHS use: SOLVER = "highs"

WINDOW = 730          # hours per rolling window (12 windows per year)
HOURS = 8760
DAY = 24              # demand is balanced per 24-hour block
BIG = 1e6             # size of "unlimited" sources, sinks and buffers
WACC = 0.08

# =====================================================================
# 2. Input data (paper_energy_2024_input_base_10op.xlsx and the paper's Table 1)
#    Capex per MW = SpineOpt unit_investment_cost x 12 x lifetime / unit size.
#    Fixed O&M (fom) in EUR per MW per hour, as in the SpineOpt input.
# =====================================================================
# solar (existing) and grid
PV_CAPACITY = 304
GRID_CAPACITY = 1000
GRID_TARIFF = 11.70241286863271           # EUR/MWh, on imports
HEAT_PRICE = 18.57908847184987            # EUR/MWh heat sold
WATER_PRICE = 0.001486595174262735        # EUR/kg
CO2_PRICE = 26.81                         # EUR/t

# electrolyzer: up to 52 MW electricity input
EL_MAX = 52
EL_CAPEX = 1_900_000                      # EUR per MW electricity input
EL_LIFETIME = 25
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

# CO2 vaporizer: up to 100 t/h
VAP_MAX = 100
VAP_CAPEX = 500_000                       # EUR per t/h
VAP_LIFETIME = 20
VAP_POWER_PER_CO2 = 0.003529412           # MWh electricity per t CO2

# methanol reactor: up to 52 MW raw methanol output
REACTOR_MAX = 52
REACTOR_CAPEX = 1.0                       # EUR per MW raw methanol (capex is booked with the distillation tower)
REACTOR_LIFETIME = 30
REACTOR_FOM = 4.45                        # EUR/MW raw methanol/h
REACTOR_H2_PER_RAW = 1.041666666666667
REACTOR_H2_PER_CO2 = 5.173496722238861
REACTOR_RAW_PER_HEAT = 4.32
REACTOR_RAMP = 0.5                        # share of reactor size per hour
REACTOR_POWER_PER_RAW = 1 / 52            # MWh electricity per MWh raw methanol (was the on-cost: spot price x 1 per 52 MW unit)

# distillation tower: up to 52 MW methanol output
DIST_MAX = 52
DIST_CAPEX = 1_350_000                    # EUR per MW methanol
DIST_LIFETIME = 30
DIST_RAW_PER_MEOH = 1.257861635220126
DIST_RAW_PER_STEAM = 17.27790174382867

# electric steam plant: up to 100 MW electricity input
STEAM_MAX = 100
STEAM_CAPEX = 150_000                     # EUR per MW electricity input
STEAM_LIFETIME = 20
STEAM_FOM = 0.1192922374429224
STEAM_POWER_PER_STEAM = 0.99
STEAM_POWER_PER_WATER = 0.000724378

# storages
H2ST_MAX = 5479                           # MWh
H2ST_CAPEX = 121_000                      # EUR/MWh
H2ST_LIFETIME = 25
H2ST_LOSS = 0.0432641649191992            # share lost per hour
H2ST_OUT_EFF = 0.88
MEOHST_MAX = 2640                         # MWh
MEOHST_CAPEX = 139.5868230948171          # EUR/MWh
MEOHST_LIFETIME = 25
MEOHST_EFF = 0.99984                      # in and out

# methanol demand
METHANOL_DEMAND = 20.1928                 # MW
METHANOL_LHV = 19.9 / 3.6                 # MWh per tonne

# PV costs, only for the LCOM (paper's Table 1; 20 years as in the paper's LCOM)
PV_CAPEX = 560_000                        # EUR/MW
PV_FOM_YEAR = 11_300                      # EUR/MW/year
PV_LIFETIME = 20


def annuity(capex, lifetime):
    """Yearly cost of an up-front capex (EUR per year)."""
    return capex * WACC / (1 - (1 + WACC) ** -lifetime)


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
# Cost per MW of PyPSA capacity (bus0 for links) and per year:
#   capacity part = annuity, fixed O&M part = fom x 8760 h
share = 1.0
annuity_part = {}   # EUR per MW (or MWh) per year, used for the cost report
fom_part = {}

# electrolyzer: one link per load band, sizes tied together (section 5)
el_bands = [f"electrolyzer_{i}" for i in range(10)]
for i in range(10):
    annuity_part[el_bands[i]] = annuity(EL_CAPEX, EL_LIFETIME) * share
    fom_part[el_bands[i]] = EL_FOM * HOURS
    n.add("Link", el_bands[i], bus0="power", bus1="h2", bus2="heat", bus3="water",
          efficiency=EL_EFF[i],
          efficiency2=EL_EFF[i] / EL_H2_PER_HEAT,
          efficiency3=-1 / EL_POWER_PER_WATER,
          marginal_cost=WATER_PRICE / EL_POWER_PER_WATER,
          p_nom_extendable=True, p_nom_max=EL_WIDTH[i] * EL_MAX,
          capital_cost=annuity_part[el_bands[i]] + fom_part[el_bands[i]])

annuity_part["co2_vaporizer"] = annuity(VAP_CAPEX, VAP_LIFETIME) * share
fom_part["co2_vaporizer"] = 0.0
n.add("Link", "co2_vaporizer", bus0="co2", bus1="vaporized_co2", bus2="power",
      efficiency=1, efficiency2=-VAP_POWER_PER_CO2,
      marginal_cost=CO2_PRICE,
      p_nom_extendable=True, p_nom_max=VAP_MAX,
      capital_cost=annuity_part["co2_vaporizer"])

# reactor: PyPSA capacity is measured on its H2 input, so costs per MW raw methanol
# are divided by REACTOR_H2_PER_RAW
annuity_part["ch3oh_reactor"] = annuity(REACTOR_CAPEX, REACTOR_LIFETIME) * share / REACTOR_H2_PER_RAW
fom_part["ch3oh_reactor"] = REACTOR_FOM * HOURS / REACTOR_H2_PER_RAW
n.add("Link", "ch3oh_reactor", bus0="h2", bus1="raw_ch3oh", bus2="vaporized_co2",
      bus3="heat", bus4="power",
      efficiency=1 / REACTOR_H2_PER_RAW,
      efficiency2=-1 / REACTOR_H2_PER_CO2,
      efficiency3=1 / REACTOR_H2_PER_RAW / REACTOR_RAW_PER_HEAT,
      efficiency4=-REACTOR_POWER_PER_RAW / REACTOR_H2_PER_RAW,
      p_nom_extendable=True, p_nom_max=REACTOR_MAX * REACTOR_H2_PER_RAW,
      ramp_limit_up=REACTOR_RAMP, ramp_limit_down=REACTOR_RAMP,
      capital_cost=annuity_part["ch3oh_reactor"] + fom_part["ch3oh_reactor"])

# distillation: PyPSA capacity is measured on its raw methanol input
annuity_part["dist_tower"] = annuity(DIST_CAPEX, DIST_LIFETIME) * share / DIST_RAW_PER_MEOH
fom_part["dist_tower"] = 0.0
n.add("Link", "dist_tower", bus0="raw_ch3oh", bus1="ch3oh", bus2="steam",
      efficiency=1 / DIST_RAW_PER_MEOH,
      efficiency2=-1 / DIST_RAW_PER_STEAM,
      p_nom_extendable=True, p_nom_max=DIST_MAX * DIST_RAW_PER_MEOH,
      capital_cost=annuity_part["dist_tower"])

annuity_part["steam_plant"] = annuity(STEAM_CAPEX, STEAM_LIFETIME) * share
fom_part["steam_plant"] = STEAM_FOM * HOURS
n.add("Link", "steam_plant", bus0="power", bus1="steam", bus2="water",
      efficiency=1 / STEAM_POWER_PER_STEAM,
      efficiency2=-1 / STEAM_POWER_PER_WATER,
      marginal_cost=WATER_PRICE / STEAM_POWER_PER_WATER,
      p_nom_extendable=True, p_nom_max=STEAM_MAX,
      capital_cost=annuity_part["steam_plant"] + fom_part["steam_plant"])

# ---- storages (cyclic: same level at the start and end of the year) ----
# H2 storage with SpineOpt's loss formula: the store sits behind two links that scale
# the flows by 1/(1+loss) and (1+loss), and loses loss/(1+loss) per hour
annuity_part["h2_st"] = annuity(H2ST_CAPEX, H2ST_LIFETIME) * share
fom_part["h2_st"] = 0.0
n.add("Link", "h2_st_loss_in", bus0="h2_st", bus1="h2_st_store",
      efficiency=1 / (1 + H2ST_LOSS), p_nom=BIG)
n.add("Link", "h2_st_loss_out", bus0="h2_st_store", bus1="h2_st",
      efficiency=1 + H2ST_LOSS, p_nom=BIG)
n.add("Store", "h2_st", bus="h2_st_store", e_nom_extendable=True, e_nom_max=H2ST_MAX, e_cyclic=True,
      standing_loss=H2ST_LOSS / (1 + H2ST_LOSS), capital_cost=annuity_part["h2_st"])

annuity_part["ch3oh_st"] = annuity(MEOHST_CAPEX, MEOHST_LIFETIME) * share
fom_part["ch3oh_st"] = 0.0
n.add("Store", "ch3oh_st", bus="ch3oh_st", e_nom_extendable=True, e_nom_max=MEOHST_MAX, e_cyclic=True,
      capital_cost=annuity_part["ch3oh_st"])

# ---- methanol demand, balanced per 24 h block ----
# same blocks as in stage 2: they restart at every window start (730 h = 30 x 24 h + one 10 h block); a buffer
# that must be empty at the end of every block makes each block's delivery = its demand
block_end = pd.Series(1.0, index=snapshots)
for w in windows:
    for i in range(DAY - 1, len(w), DAY):
        block_end[w[i]] = 0.0
    block_end[w[-1]] = 0.0
n.add("Load", "methanol_demand", bus="ch3oh_demand", p_set=METHANOL_DEMAND)
n.add("Store", "demand_buffer", bus="ch3oh_demand", e_nom=BIG,
      e_min_pu=-block_end, e_max_pu=block_end)

# links with fewer buses get an unused efficiency2/3/4 of NaN; set it to 1 to keep PyPSA quiet
eff_cols = ["efficiency2", "efficiency3", "efficiency4"]
n.links[eff_cols] = n.links[eff_cols].fillna(1.0)


# =====================================================================
# 5. Extra rule
# =====================================================================
def extra_rules(n, sns):
    m = n.model
    # the 10 electrolyzer bands are one electrolyzer: fixed size ratios
    size = m["Link-p_nom"]
    band0 = size.loc[["electrolyzer_0"]]
    for i in range(1, 10):
        band_i = size.loc[[f"electrolyzer_{i}"]].assign_coords(name=["electrolyzer_0"])
        m.add_constraints(band_i == EL_WIDTH[i] / EL_WIDTH[0] * band0, name=f"el_band_{i}")


# =====================================================================
# 6. Solve the whole year at once
# =====================================================================
status, condition = n.optimize(solver_name=SOLVER,
                               solver_options=SOLVER_OPTIONS,
                               extra_functionality=extra_rules,
                               io_api="direct",                  # hand the model straight to the solver (fast)
                               include_objective_constant=False)
assert status == "ok", condition


# =====================================================================
# 7. Results
# =====================================================================
def link_cost(name):
    """Variable cost of one link over the year."""
    if name in n.links_t.marginal_cost:
        price = n.links_t.marginal_cost[name]
    else:
        price = n.links.marginal_cost[name]
    return (price * n.links_t.p0[name]).sum()


ext_links = [name for name in n.links.index if n.links.p_nom_extendable[name]]
ext_stores = [name for name in n.stores.index if n.stores.e_nom_extendable[name]]
size = pd.concat([n.links.p_nom_opt[ext_links], n.stores.e_nom_opt[ext_stores]])

capacity = sum(annuity_part[name] * size[name] for name in size.index)
fom = sum(fom_part[name] * size[name] for name in size.index)
variable = sum(link_cost(name) for name in n.links.index)
variable += sum((n.generators.marginal_cost[g] * n.generators_t.p[g]).sum()
                for g in n.generators.index)
year_cost = capacity + fom + variable

methanol_t = n.links_t.p0["ch3oh_delivery"].sum() / METHANOL_LHV
pv_cost = (annuity(PV_CAPEX, PV_LIFETIME) + PV_FOM_YEAR) * PV_CAPACITY
print("\nYear cost [EUR]")
print(f"capacity {capacity:,.2f}   fom {fom:,.2f}   variable {variable:,.2f}")
print(f"Year cost (plant, without PV): {year_cost:,.2f} EUR")
print(f"Methanol delivered: {methanol_t:,.0f} t")
print(f"LCOM without PV cost: {year_cost / methanol_t:,.2f} EUR/t")
print(f"LCOM with PV cost:    {(year_cost + pv_cost) / methanol_t:,.2f} EUR/t")

sizes = pd.Series({
    "electrolyzer [MW el]": n.links.p_nom_opt[el_bands].sum(),
    "co2_vaporizer [t/h]": n.links.p_nom_opt["co2_vaporizer"],
    "ch3oh_reactor [MW raw]": n.links.p_nom_opt["ch3oh_reactor"] / REACTOR_H2_PER_RAW,
    "dist_tower [MW methanol]": n.links.p_nom_opt["dist_tower"] / DIST_RAW_PER_MEOH,
    "steam_plant [MW el]": n.links.p_nom_opt["steam_plant"],
    "h2_st [MWh]": n.stores.e_nom_opt["h2_st"],
    "ch3oh_st [MWh]": n.stores.e_nom_opt["ch3oh_st"],
})
print("\nSizes built")
print(sizes.round(2).to_string())

# ---- reactor operation: hours with (almost) zero output ----
raw = -n.links_t.p1["ch3oh_reactor"]                      # MW raw methanol
zero = raw < 0.01
stretches = (zero != zero.shift()).cumsum()[zero].value_counts()
print(f"\nReactor output: max {raw.max():.2f} MW, mean {raw.mean():.2f} MW raw methanol")
print(f"Hours at zero output: {zero.sum()} in {len(stretches)} stretches, "
      f"longest {stretches.max() if len(stretches) else 0} h")

# ---- save the sizes (PyPSA capacity of every link and store) for stage 2 ----
size.rename("size").to_csv(Path(__file__).parent / "stage1_sizes.csv", index_label="name")
pd.Series({"capacity": capacity, "fom": fom, "variable": variable, "year_cost": year_cost,
           "lcom_without_pv": year_cost / methanol_t,
           "lcom_with_pv": (year_cost + pv_cost) / methanol_t},
          name="value").to_csv(Path(__file__).parent / "stage1_summary.csv", index_label="item")
