# dm+d coverage test

Pulls the latest NHSBSA dm+d release from NHS TRUD and checks it against Streamline's product range
(toxins, fillers, weight loss, clinic consumables). Results land in `results/`.

Needs one Actions secret: `TRUD_API_KEY`. Run it from the Actions tab (workflow_dispatch) or by editing `RUN`.
