# Exact PyPSA replica of the SpineOpt case base_10op (paper_energy_2024)
# ----------------------------------------------------------------------
# Rebuilds the SpineOpt model with every number written out below and solves it
# exactly the way SpineOpt did: 12 rolling windows of 730 hours, SpineOpt's cost
# conventions and its special rules. At the end it compares the cost of every
# window with SpineOpt's result. Expected: windows 1, 2, 3, 5, 8, 11 and 12 match to
# the cent; the others differ by up to 183 EUR because of SpineOpt's methanol-storage
# re-purchases; year total 1,921,039.49 vs SpineOpt 1,921,371.89 (difference -332.40 EUR).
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
VAP_POWER_PER_CO2 = 0.003529412           # MWh electricity per t CO2

# methanol reactor: 52 MW raw methanol, on/off, fixed at full size
REACTOR_UNIT = 52
REACTOR_COST = 0.1444444444444445               # EUR per unit
REACTOR_FOM = 4.45                              # EUR/MW/h
REACTOR_H2_PER_RAW = 1.041666666666667          # 1/0.96: 1 MWh of raw methanol needs 1.0417 MWh of H2
REACTOR_H2_PER_CO2 = 5.173496722238861          # 5.17 MWh of H2 per 1 tonne of CO2
REACTOR_RAW_PER_HEAT = 4.32                     # 4.32 MWh of raw methanol per 1 MWh of heat

# distillation tower: unit = 52 MW methanol output
DIST_UNIT = 52
DIST_COST = 195000                              # EUR per unit
DIST_RAW_PER_MEOH = 1.257861635220126           # 1.258 MWh of raw methanol becomes 1 MWh of pure methanol
DIST_RAW_PER_STEAM = 17.27790174382867          # 1 MWh of steam per 17.28 MWh of raw methanol.

# electric steam plant: unit = 100 MW electricity input
STEAM_UNIT = 100
STEAM_COST = 62500                        # EUR per unit
STEAM_FOM = 0.1192922374429224            # EUR/MW/h
STEAM_POWER_PER_STEAM = 0.99              # 0.99 MWh of electricity per MWh of steam,
                                          # so 1 MWh of electricity gives 1.0101 MWh of steam. 
                                          # That's an efficiency above 100 %. 
                                          # It comes from how SpineOpt's fix_ratio is defined
STEAM_POWER_PER_WATER = 0.000724378       # MWh electricity per kg water

# storages: one unit each
H2ST_UNIT = 5479                          # MWh
H2ST_COST = 2209863.333333333
H2ST_LOSS = 0.0432641649191992            # share lost per hour
H2ST_OUT_EFF = 0.88
MEOHST_UNIT = 2640                        # MWh
MEOHST_COST = 1228.36404243439
MEOHST_EFF = 0.99984                      # in and out

# methanol demand and the stock rule
METHANOL_DEMAND = 20.1928                 # MW
METHANOL_STOCK = 969.2543999999999        # MWh at the end of every window (48 h of demand)
FIRST_STOCK_TIME = "2019-01-31 09:00"     # before this hour SpineOpt has no lower bound on the stock

# SpineOpt's total cost per window, for the comparison at the end
SPINE_TOTALS = [1729631.977126, 631171.311081, 330892.003957, -648996.939166,
                -764034.598546, -802131.521623, -708071.243294, -495439.499515,
                -56249.040566, 436598.809709, 1169942.67276, 1098057.9602]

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
# capital_cost per MW and per window = (investment cost + fom x unit size x 730 h) / unit size
# electrolyzer: one link per load band, sizes tied together (section 5)
el_bands = [f"electrolyzer_{i}" for i in range(10)]
for i in range(10):
    n.add("Link", el_bands[i], bus0="power", bus1="h2", bus2="heat", bus3="water",
          efficiency=EL_EFF[i],
          efficiency2=EL_EFF[i] / EL_H2_PER_HEAT,
          efficiency3=-1 / EL_POWER_PER_WATER,
          marginal_cost=WATER_PRICE / EL_POWER_PER_WATER,
          p_nom_extendable=True, p_nom_max=EL_WIDTH[i] * EL_UNIT,
          capital_cost=(EL_COST + EL_FOM * EL_UNIT * WINDOW) / EL_UNIT)

n.add("Link", "co2_vaporizer", bus0="co2", bus1="vaporized_co2", bus2="power",
      efficiency=1, efficiency2=-VAP_POWER_PER_CO2,
      marginal_cost=CO2_PRICE,
      p_nom_extendable=True, p_nom_max=VAP_UNIT,
      capital_cost=VAP_COST / VAP_UNIT)

n.add("Link", "ch3oh_reactor", bus0="h2", bus1="raw_ch3oh", bus2="vaporized_co2", bus3="heat",
      efficiency=1 / REACTOR_H2_PER_RAW,
      efficiency2=-1 / REACTOR_H2_PER_CO2,
      efficiency3=1 / REACTOR_H2_PER_RAW / REACTOR_RAW_PER_HEAT,
      p_nom=REACTOR_UNIT * REACTOR_H2_PER_RAW,
      committable=True, min_down_time=48, up_time_before=1, down_time_before=0,
      ramp_limit_up=0.5, ramp_limit_down=0.5,
      ramp_limit_start_up=0.5, ramp_limit_shut_down=0.5,
      stand_by_cost=ts["spot_price"])

n.add("Link", "dist_tower", bus0="raw_ch3oh", bus1="ch3oh", bus2="steam",
      efficiency=1 / DIST_RAW_PER_MEOH,
      efficiency2=-1 / DIST_RAW_PER_STEAM,
      p_nom_extendable=True, p_nom_max=DIST_UNIT * DIST_RAW_PER_MEOH,
      capital_cost=DIST_COST / (DIST_UNIT * DIST_RAW_PER_MEOH))

n.add("Link", "steam_plant", bus0="power", bus1="steam", bus2="water",
      efficiency=1 / STEAM_POWER_PER_STEAM,
      efficiency2=-1 / STEAM_POWER_PER_WATER,
      marginal_cost=WATER_PRICE / STEAM_POWER_PER_WATER,
      p_nom_extendable=True, p_nom_max=STEAM_UNIT,
      capital_cost=(STEAM_COST + STEAM_FOM * STEAM_UNIT * WINDOW) / STEAM_UNIT)

# ---- storages ----
# H2 storage with SpineOpt's loss formula: the store sits behind two links that scale
# the flows by 1/(1+loss) and (1+loss), and loses loss/(1+loss) per hour
n.add("Link", "h2_st_loss_in", bus0="h2_st", bus1="h2_st_store",
      efficiency=1 / (1 + H2ST_LOSS), p_nom=BIG)
n.add("Link", "h2_st_loss_out", bus0="h2_st_store", bus1="h2_st",
      efficiency=1 + H2ST_LOSS, p_nom=BIG)
n.add("Store", "h2_st", bus="h2_st_store", e_nom_extendable=True, e_nom_max=H2ST_UNIT,
      standing_loss=H2ST_LOSS / (1 + H2ST_LOSS), capital_cost=H2ST_COST / H2ST_UNIT)

# methanol storage: no lower bound before the first stock rule (as in SpineOpt)
no_bound = pd.Series(0.0, index=snapshots)
no_bound[snapshots < FIRST_STOCK_TIME] = -1000.0
n.add("Store", "ch3oh_st", bus="ch3oh_st", e_nom_extendable=True, e_nom_max=MEOHST_UNIT,
      e_min_pu=no_bound, capital_cost=MEOHST_COST / MEOHST_UNIT)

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
investment_part = {name: EL_COST / EL_UNIT for name in el_bands}
investment_part.update({"co2_vaporizer": VAP_COST / VAP_UNIT,
                        "dist_tower": DIST_COST / (DIST_UNIT * DIST_RAW_PER_MEOH),
                        "steam_plant": STEAM_COST / STEAM_UNIT,
                        "h2_st": H2ST_COST / H2ST_UNIT,
                        "ch3oh_st": MEOHST_COST / MEOHST_UNIT})
rows = []

for k, w in enumerate(windows, start=1):
    before = pd.concat([n.links.p_nom_min[ext_links], n.stores.e_nom_min[ext_stores]])

    status, condition = n.optimize(snapshots=w, solver_name=SOLVER,
                                   solver_options=SOLVER_OPTIONS,
                                   extra_functionality=extra_rules,
                                   io_api="direct",                  # hand the model straight to the solver (fast)
                                   include_objective_constant=False)
    assert status == "ok", condition

    after = pd.concat([n.links.p_nom_opt[ext_links], n.stores.e_nom_opt[ext_stores]])

    # ---- this window's costs in SpineOpt's terms ----
    investment = sum(investment_part[name] * (after[name] - before[name]) for name in after.index)
    if k == 1:
        investment += REACTOR_COST                       # the reactor is bought in window 1
    fom = (EL_FOM * after[el_bands].sum() + STEAM_FOM * after["steam_plant"]
           + REACTOR_FOM * REACTOR_UNIT) * len(w)
    variable = sum(link_cost(name, w) for name in n.links.index)
    variable += sum((n.generators.marginal_cost[g] * n.generators_t.p[g].loc[w]).sum()
                    for g in n.generators.index if not g.startswith("slack"))
    slack = sum((n.generators.marginal_cost[g] * n.generators_t.p[g].loc[w]).sum()
                for g in n.generators.index if g.startswith("slack"))
    reactor_on = (ts["spot_price"].loc[w] * n.links_t.status["ch3oh_reactor"].loc[w]).sum()
    total = investment + fom + variable + slack + reactor_on

    rows.append({"window": k, "investment": investment, "fom": fom, "variable": variable,
                 "reactor_on": reactor_on, "slack": slack, "total": total,
                 "spineopt_total": SPINE_TOTALS[k - 1]})
    print(f"window {k:2d}: {total:14,.2f} EUR   SpineOpt {SPINE_TOTALS[k - 1]:14,.2f}")

    # ---- carry storage levels and built capacity into the next window ----
    n.stores.e_initial = n.stores_t.e.loc[w[-1]]
    n.links.loc[ext_links, "p_nom_min"] = n.links.loc[ext_links, "p_nom_opt"]
    n.stores.loc[ext_stores, "e_nom_min"] = n.stores.loc[ext_stores, "e_nom_opt"]

# =====================================================================
# 7. Results
# =====================================================================
costs = pd.DataFrame(rows).set_index("window")
costs["difference"] = costs["total"] - costs["spineopt_total"]
print("\nCost per window [EUR]")
print(costs.round(2).to_string())
print(f"\nYear: replica {costs.total.sum():,.2f}  SpineOpt {costs.spineopt_total.sum():,.2f}  "
      f"difference {costs.difference.sum():,.2f} EUR")

units = pd.Series({
    "electrolyzer": n.links.p_nom_opt[el_bands].sum() / EL_UNIT,
    "co2_vaporizer": n.links.p_nom_opt["co2_vaporizer"] / VAP_UNIT,
    "dist_tower": n.links.p_nom_opt["dist_tower"] / (DIST_UNIT * DIST_RAW_PER_MEOH),
    "steam_plant": n.links.p_nom_opt["steam_plant"] / STEAM_UNIT,
    "ch3oh_reactor": 1.0,
    "h2_st": n.stores.e_nom_opt["h2_st"] / H2ST_UNIT,
    "ch3oh_st": n.stores.e_nom_opt["ch3oh_st"] / MEOHST_UNIT,
})
print("\nUnits built (share of one unit)")
print(units.round(5).to_string())
print("SpineOpt: electrolyzer 0.82803, co2_vaporizer 0.06176, dist_tower 0.46896, "
      "steam_plant 0.01758, ch3oh_reactor 1, h2_st 0, ch3oh_st 0.90738 (incl. re-purchases)")

costs.to_csv(Path(__file__).parent / "replica_base_10op_costs.csv")

# =====================================================================
# 8. LCOM with the paper's method (Giehl et al. 2025, Eq. 11, Fig. 10, Table 3)
#    LCOM = (sum of capex x CRF  +  annual costs  -  annual revenues) / methanol [t]
#    - one lifetime for everything: 20 years, WACC 8 %  ->  CRF = 0.10185
#    - capex per MW / MWh from the paper's Table 1 (status quo), on the sizes built
#    - annual costs and revenues = this replica's results over the 12 windows
#    - the existing PV plant is included (investment and fixed O&M)
# =====================================================================
LIFETIME = 20
WACC = 0.08
CRF = WACC / (1 - (1 + WACC) ** -LIFETIME)
METHANOL_LHV = 19.9 / 3.6                 # MWh per tonne

# Table 1 capex [EUR per MW, per t/h or per MWh] and the PV plant's fixed O&M
CAPEX = {"pv": 560_000, "electrolyzer": 1_900_000, "dist_tower": 1_350_000,
         "co2_vaporizer": 500_000, "steam_plant": 150_000,
         "h2_st": 121_000, "ch3oh_st": 139.58}
PV_FOM_YEAR = 11_300                      # EUR/MW/year

# ---- sizes built (MW of the unit's own reference flow, as in Table 1) ----
size = {"pv": PV_CAPACITY,
        "electrolyzer": n.links.p_nom_opt[el_bands].sum(),                      # MW el
        "dist_tower": n.links.p_nom_opt["dist_tower"] / DIST_RAW_PER_MEOH,      # MW methanol
        "co2_vaporizer": n.links.p_nom_opt["co2_vaporizer"],                    # t/h
        "steam_plant": n.links.p_nom_opt["steam_plant"],                        # MW el
        "h2_st": n.stores.e_nom_opt["h2_st"],                                   # MWh
        "ch3oh_st": n.stores.e_nom_opt["ch3oh_st"]}                             # MWh
year = snapshots
flow = n.links_t.p0.loc[year]
spot = ts["spot_price"].loc[year]

# ---- step 1: methanol produced ----
methanol_t = flow["ch3oh_delivery"].sum() / METHANOL_LHV

# ---- step 2: investment blocks, EUR per year ----
inv = {
    "PV":           CAPEX["pv"] * size["pv"] * CRF,
    "Electrolyser": CAPEX["electrolyzer"] * size["electrolyzer"] * CRF,
    "Methanol":     CAPEX["dist_tower"] * size["dist_tower"] * CRF,   # reactor capex is 0
    "Other Units":  (CAPEX["co2_vaporizer"] * size["co2_vaporizer"]
                     + CAPEX["steam_plant"] * size["steam_plant"]) * CRF,
    "Storage":      (CAPEX["h2_st"] * size["h2_st"] + CAPEX["ch3oh_st"] * size["ch3oh_st"]) * CRF,
}

# ---- step 3: operating blocks, EUR per year (costs +, revenues -) ----
fom_el = EL_FOM * size["electrolyzer"] * len(year)
fom_reactor = REACTOR_FOM * REACTOR_UNIT * len(year)
fom_steam = STEAM_FOM * size["steam_plant"] * len(year)
fom_pv = PV_FOM_YEAR * PV_CAPACITY
reactor_on_cost = (spot * n.links_t.status["ch3oh_reactor"].loc[year]).sum()
water = (WATER_PRICE / EL_POWER_PER_WATER * flow[el_bands].sum(axis=1).sum()
         + WATER_PRICE / STEAM_POWER_PER_WATER * flow["steam_plant"].sum())
ops = {
    "Power":            (spot * flow["grid_import"]).sum(),              # spot price on imports
    "Grid":             GRID_TARIFF * flow["grid_import"].sum(),         # tariff on imports
    "CO2 + Water":      CO2_PRICE * flow["co2_vaporizer"].sum() + water,
    "Other":            fom_el + fom_reactor + fom_steam + fom_pv + reactor_on_cost,
    "District Heating": -HEAT_PRICE * flow["district_heating"].sum(),
    "Power Market":     -(spot * flow["grid_export"]).sum(),             # PV / power sold
}

# ---- step 4: LCOM ----
blocks = pd.Series({**inv, **ops})
per_t = blocks / methanol_t
fig10 = pd.Series({"PV": 542, "Electrolyser": 260, "Methanol": 105, "Other Units": 11,
                   "Storage": 1, "Power": 207, "Grid": 71, "CO2 + Water": 41, "Other": 244,
                   "District Heating": -107, "Power Market": -289})
table = pd.DataFrame({"EUR/year": blocks.round(0), "EUR/t": per_t.round(2),
                      "paper Fig. 10 [EUR/t]": fig10})
table["difference [EUR/t]"] = (table["EUR/t"] - table["paper Fig. 10 [EUR/t]"]).round(2)

lcom = blocks.sum() / methanol_t
lcom_no_pv_revenue = lcom - per_t["Power Market"]

print("\n================ LCOM, paper method ================")
print(f"CRF (8 %, {LIFETIME} years): {CRF:.5f}")
print(f"Methanol produced: {methanol_t:,.1f} t")
print(table.to_string())
print("\n'Other' in detail [EUR/year]: "
      f"electrolyzer FOM {fom_el:,.0f}, reactor FOM {fom_reactor:,.0f}, "
      f"steam FOM {fom_steam:,.0f}, PV FOM {fom_pv:,.0f}, reactor on-cost {reactor_on_cost:,.0f}")
print(f"\nLCOM with PV revenue:    {lcom:,.2f} EUR/t   (paper Table 3: 1,086.15)")
print(f"LCOM without PV revenue: {lcom_no_pv_revenue:,.2f} EUR/t   (paper Table 3: 1,375.31)")

# check: the operating blocks must equal the replica's year cost minus its investment part
check = costs[["fom", "variable", "reactor_on", "slack"]].sum().sum() + fom_pv
print(f"Check, operating blocks vs replica cost table: {sum(ops.values()):,.0f} vs {check:,.0f} EUR")
table.to_csv(Path(__file__).parent / "replica_base_10op_lcom.csv")
