# PyPSA models of the Kassø e-methanol hub (base_10op)

PyPSA versions of the SpineOpt case `paper_energy_2024_input_base_10op.xlsx`

## Files

| File | What it is |
|---|---|
| `replica_base_10op.py` | Exact replica of SpineOpt: 12 rolling windows of 730 h, SpineOpt's cost rules and quirks. Section 8 computes the LCOM with the paper's method. |
| `replica_base_10op_annuity.py` | Replica with only the investment cost changed to an annuity. |
| `replica_base_10op_adjusted_milp.py` | Annuity costs, reactor sized by the model, reactor on/off, 48 h methanol stock at window ends. |
| `replica_base_10op_adjusted.py` | As above, but pure LP: no reactor on/off, no stock rule. |
| `methanol_hub_base_10op.py` | Clean model: one full-year LP with annuity costs. |
| `methanol_hub_simple.py` | Same clean model, written more simply. |

## Run

Put `base_10op_timeseries.csv` (solar availability, spot price, reactor on-cost) in this folder, then:

```
python replica_base_10op.py
```

The scripts use Gurobi by default; change `SOLVER` at the top for HiGHS.
