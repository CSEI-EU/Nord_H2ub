# Clean PyPSA model of the Kassø e-methanol hub (base_10op data)
# One full year, plain LP, annualised investment costs.
# Needs base_10op_timeseries.csv in the folder you run it from.

import pandas as pd
import pypsa

# ---------------------------------------------------------------
# Settings
# ---------------------------------------------------------------
wacc = 0.08
hours = 8760

# annuity factors: share of the capex paid every year
af_20 = wacc / (1 - (1 + wacc) ** -20)    # 20 years
af_25 = wacc / (1 - (1 + wacc) ** -25)    # 25 years
af_30 = wacc / (1 - (1 + wacc) ** -30)    # 30 years

# ---------------------------------------------------------------
# Input data (from paper_energy_2024_input_base_10op.xlsx)
# ---------------------------------------------------------------
# electricity
pv_capacity = 304            # MW, existing
grid_capacity = 1000         # MW
grid_tariff = 11.7024        # EUR/MWh, on imports only

# electrolyzer (size measured on electricity input)
el_max = 52                  # MW
el_capex = 1_900_000         # EUR/MW, 25 years
el_fom = 4.34 * hours        # EUR/MW/year
el_water = 1 / 0.00585       # kg water per MWh electricity
el_heat = 1 / 1.76           # MWh heat per MWh hydrogen

# electrolyzer efficiency curve: 10 load bands
# width = share of the electrolyzer size, eff = MWh H2 per MWh electricity in that band
el_band_width = [0.130774, 0.096581, 0.096581, 0.096581, 0.096581,
                 0.096581, 0.096581, 0.096581, 0.096581, 0.096581]
el_band_eff = [0.79275, 0.79146, 0.77728, 0.75089, 0.73769,
               0.73769, 0.72213, 0.70658, 0.70658, 0.67980]

# CO2 vaporizer (size in t CO2 per hour)
vap_max = 100                # t/h
vap_capex = 500_000          # EUR per t/h, 20 years
vap_power = 0.003529         # MWh electricity per t CO2

# methanol reactor (size measured on raw methanol output)
reactor_max = 52             # MW raw methanol
reactor_fom = 4.45 * hours   # EUR/MW/year (its capex is counted with the distillation)
reactor_h2 = 1.041667        # MWh H2 per MWh raw methanol
reactor_co2 = 1 / 5.173497   # t CO2 per MWh H2
reactor_heat = 1 / 4.32      # MWh heat per MWh raw methanol

# distillation (size measured on methanol output)
dist_max = 52                # MW methanol
dist_capex = 1_350_000       # EUR/MW, 30 years
dist_raw = 1.257862          # MWh raw methanol per MWh methanol
dist_steam = 1 / 17.27790    # MWh steam per MWh raw methanol

# electric steam plant (size measured on electricity input)
steam_max = 100              # MW
steam_capex = 150_000        # EUR/MW, 20 years
steam_fom = 0.11929 * hours  # EUR/MW/year
steam_eff = 1 / 0.99         # MWh steam per MWh electricity (as in the input: above 1!)
steam_water = 1 / 0.000724378  # kg water per MWh electricity

# storages
h2_store_max = 5479          # MWh
h2_store_capex = 121_000     # EUR/MWh, 25 years
h2_store_loss = 0.04326      # share lost per hour (as in the input: very high!)
h2_store_out_eff = 0.88      # efficiency when taking hydrogen out

meoh_store_max = 2640        # MWh
meoh_store_capex = 139.59    # EUR/MWh, 25 years

# prices and demand
water_price = 0.0014866      # EUR/kg
co2_price = 26.81            # EUR/t
heat_price = 18.579          # EUR/MWh heat sold to district heating
methanol_demand = 20.1928    # MW, every hour

# ---------------------------------------------------------------
# Time series: solar availability (0-1) and spot price (EUR/MWh)
# ---------------------------------------------------------------
ts = pd.read_csv("C:/Users/kar.eco/Documents/GitHub/Nord_H2ub/Spine_Projects/06_thesis/model_extension/base_10op_timeseries.csv", index_col="snapshot", parse_dates=True)

# ---------------------------------------------------------------
# Network
# ---------------------------------------------------------------
n = pypsa.Network()
n.set_snapshots(ts.index)

n.add("Bus", "power")
n.add("Bus", "h2")
n.add("Bus", "heat")
n.add("Bus", "steam")
n.add("Bus", "raw_methanol")
n.add("Bus", "methanol")
n.add("Bus", "co2")
n.add("Bus", "co2_vaporized")
n.add("Bus", "water")
n.add("Bus", "h2_store")

# electricity: existing solar, buying and selling at the spot price
n.add("Generator", "solar", bus="power", p_nom=pv_capacity, p_max_pu=ts["solar_cf"])
n.add("Generator", "grid_buy", bus="power", p_nom=grid_capacity,
      marginal_cost=ts["spot_price"] + grid_tariff)
n.add("Generator", "grid_sell", bus="power", p_nom=grid_capacity,
      p_min_pu=-1, p_max_pu=0, marginal_cost=ts["spot_price"])

# inputs bought, heat sold
n.add("Generator", "water_supply", bus="water", p_nom=1e6, marginal_cost=water_price)
n.add("Generator", "co2_supply", bus="co2", p_nom=1000, marginal_cost=co2_price)
n.add("Generator", "heat_sale", bus="heat", p_nom=1000,
      p_min_pu=-1, p_max_pu=0, marginal_cost=heat_price)

# electrolyzer: one link per load band
for i in range(10):
    n.add("Link", f"electrolyzer_{i}",
          bus0="power", bus1="h2", bus2="heat", bus3="water",
          efficiency=el_band_eff[i],
          efficiency2=el_band_eff[i] * el_heat,
          efficiency3=-el_water,
          p_nom_extendable=True,
          p_nom_max=el_band_width[i] * el_max,
          capital_cost=el_capex * af_25 + el_fom)

# CO2 vaporizer
n.add("Link", "co2_vaporizer",
      bus0="co2", bus1="co2_vaporized", bus2="power",
      efficiency=1, efficiency2=-vap_power,
      p_nom_extendable=True, p_nom_max=vap_max,
      capital_cost=vap_capex * af_20)

# methanol reactor (input side = hydrogen)
n.add("Link", "methanol_reactor",
      bus0="h2", bus1="raw_methanol", bus2="co2_vaporized", bus3="heat",
      efficiency=1 / reactor_h2,
      efficiency2=-reactor_co2,
      efficiency3=reactor_heat / reactor_h2,
      p_nom_extendable=True, p_nom_max=reactor_max * reactor_h2,
      capital_cost=reactor_fom / reactor_h2,
      ramp_limit_up=0.5, ramp_limit_down=0.5)

# distillation (input side = raw methanol)
n.add("Link", "distillation",
      bus0="raw_methanol", bus1="methanol", bus2="steam",
      efficiency=1 / dist_raw,
      efficiency2=-dist_steam,
      p_nom_extendable=True, p_nom_max=dist_max * dist_raw,
      capital_cost=dist_capex * af_30 / dist_raw)

# electric steam plant
n.add("Link", "steam_plant",
      bus0="power", bus1="steam", bus2="water",
      efficiency=steam_eff, efficiency2=-steam_water,
      p_nom_extendable=True, p_nom_max=steam_max,
      capital_cost=steam_capex * af_20 + steam_fom)

# hydrogen storage: a store on its own bus, filled and emptied by two links
n.add("Store", "h2_storage", bus="h2_store",
      e_nom_extendable=True, e_nom_max=h2_store_max, e_cyclic=True,
      standing_loss=h2_store_loss,
      capital_cost=h2_store_capex * af_25)
n.add("Link", "h2_storage_in", bus0="h2", bus1="h2_store", p_nom=1000)
n.add("Link", "h2_storage_out", bus0="h2_store", bus1="h2",
      efficiency=h2_store_out_eff, p_nom=1000)

# methanol storage and demand
n.add("Store", "methanol_storage", bus="methanol",
      e_nom_extendable=True, e_nom_max=meoh_store_max, e_cyclic=True,
      capital_cost=meoh_store_capex * af_25)
n.add("Load", "methanol_demand", bus="methanol", p_set=methanol_demand)


# ---------------------------------------------------------------
# Extra rule: the 10 electrolyzer bands belong to ONE electrolyzer,
# so each band's size is fixed relative to band 0.
# ---------------------------------------------------------------
def electrolyzer_rule(n, snapshots):
    size = n.model["Link-p_nom"]
    band0 = size.loc[["electrolyzer_0"]]
    for i in range(1, 10):
        band_i = size.loc[[f"electrolyzer_{i}"]].assign_coords(name=["electrolyzer_0"])
        ratio = el_band_width[i] / el_band_width[0]
        n.model.add_constraints(band_i == ratio * band0, name=f"electrolyzer_band_{i}")


# ---------------------------------------------------------------
# Solve
# ---------------------------------------------------------------
n.optimize(solver_name="gurobi", extra_functionality=electrolyzer_rule)

# ---------------------------------------------------------------
# Results
# ---------------------------------------------------------------
el_size = n.links.p_nom_opt.filter(like="electrolyzer_").sum()

print()
print("Electrolyzer        [MW]  ", round(el_size, 2))
print("CO2 vaporizer       [t/h] ", round(n.links.p_nom_opt["co2_vaporizer"], 2))
print("Methanol reactor    [MW]  ", round(n.links.p_nom_opt["methanol_reactor"] / reactor_h2, 2))
print("Distillation        [MW]  ", round(n.links.p_nom_opt["distillation"] / dist_raw, 2))
print("Steam plant         [MW]  ", round(n.links.p_nom_opt["steam_plant"], 2))
print("H2 storage          [MWh] ", round(n.stores.e_nom_opt["h2_storage"], 2))
print("Methanol storage    [MWh] ", round(n.stores.e_nom_opt["methanol_storage"], 2))
print()
print("Electricity bought  [MWh] ", round(n.generators_t.p["grid_buy"].sum()))
print("Electricity sold    [MWh] ", round(-n.generators_t.p["grid_sell"].sum()))
print("Heat sold           [MWh] ", round(-n.generators_t.p["heat_sale"].sum()))
print()
print("Annual system cost  [EUR] ", round(n.objective))

# simple cost per tonne of methanol, including the existing PV plant
# (560 kEUR/MW over 35 years + 11,300 EUR/MW/year fixed O&M)
af_35 = wacc / (1 - (1 + wacc) ** -35)
pv_cost = 560_000 * pv_capacity * af_35 + 11_300 * pv_capacity
methanol_tonnes = methanol_demand * hours * 3.6 / 19.9     # LHV 19.9 GJ/t
print("Simple LCOM         [EUR/t]", round((n.objective + pv_cost) / methanol_tonnes, 2))
