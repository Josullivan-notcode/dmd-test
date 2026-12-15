# dm+d coverage test

Pulls the latest NHSBSA dm+d release from NHS TRUD and checks it against Streamline's product range
(toxins, fillers, weight loss, clinic consumables). Results land in `results/`.

Needs one Actions secret: `TRUD_API_KEY`. Run it from the Actions tab (workflow_dispatch) or by editing `RUN`.

## Search UI (`docs/`)

`docs/index.html` is a test of the ClinicQ "Streamline" prescribing tab: type-ahead search over dm+d packs,
NHS list / Drug Tariff price with an adjustable markup, legal category, GTIN, an order panel (qty, dose
instructions, delivery, payment link or clinic account) and a "Request stock" path for items not in dm+d.

Each workflow run writes `docs/data/dmd-index.json` (every live pack). Until then the page falls back to
`docs/data/sample.json` (illustrative prices). To host it: Settings > Pages > Deploy from branch `main`, folder `/docs`.
