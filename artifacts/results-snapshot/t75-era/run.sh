#!/usr/bin/env bash
# T75 run (docs/preregistrations/T75-saving-model-era-transfer.md), on the lab machine in the main checkout at
# the pre-registration commit or later. Fit on 2019-2021, test on 2025-12-12 and 2026.
source <lab scratch>/env.sh
set -euo pipefail
cd <lab worktree>
M=$(pwd)/results
fit=results/t75-era/fit
test=results/t75-era/test
frozen=results/t75-era/test-frozen
export OMP_NUM_THREADS=2 NUMBA_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2
status() { echo "$(date -u +%FT%TZ) $*" >> results/t75-era/STATUS; }
py() { uv run --locked python "$@"; }
mkdir -p $fit/components $fit/logs $test/components $test/logs $frozen/logs

# 1. Fitting components: link the ten days.
for d in 2019-03-27 2019-07-30; do ln -sfn $M/t66-saving-oot/components/$d $fit/components/$d; done
ln -sfn $M/t66-saving-oot/components/2021-08-13 $fit/components/2021-08-13
for d in 2019-10-30 2019-12-30 2020-01-30 2021-07-13; do
    ln -sfn $M/t70-fresh-days/components/$d $fit/components/$d; done
for d in 2019-01-30 2019-08-30 2019-10-18; do
    ln -sfn $M/t72-fresh-days/components/$d $fit/components/$d; done
status "fit: components linked"

# 2. Fit (T65 settings), the two fits the models stage copies.
py -m src.commands.itch_saving_fidelity train --split manifests/itch-split-t75-era.json \
    --models results/itch-models --allow-missing-symbols \
    --fit f2f4__contract --fit f2f4__cap10_rebate8 --output-dir $fit > $fit/logs/train.log 2>&1
status "fit: trained"

# 3. Test folder: models, components, shortfall extras.
py -m src.commands.itch_saving_oot models --source $fit/models --output-dir $test \
    > $test/logs/models.log 2>&1
ln -sfn $M/t65-saving-fidelity/components/2025-12-12 $test/components/2025-12-12
for d in 2026-05-15 2026-05-18 2026-06-12; do
    ln -sfn $M/t66-saving-oot/components/$d $test/components/$d; done
for d in 2025-12-12 2026-05-15 2026-05-18 2026-06-12; do
    for f in $test/components/$d/*.npz; do echo "$d $(basename $f .npz)"; done
done | xargs -r -P 4 -L 1 sh -c 'uv run --locked python -m src.commands.itch_saving_fresh day \
    data/itch/derived --day "$0" --symbol "$1" --output-dir results/t75-era/test \
    > "results/t75-era/test/logs/extras-$0-$1.log" 2>&1'
status "test: extras built ($(ls $test/extras/*/*.npz | wc -l))"

# 4. The registered test.
days=(--day 2025-12-12 --day 2026-05-15 --day 2026-05-18 --day 2026-06-12)
py -m src.commands.itch_saving_fresh report --split manifests/itch-split-v1.json \
    --model-pin recorded --output-dir $test "${days[@]}" > $test/logs/report.log 2>&1
status "test: report written"

# 5. Descriptive: the frozen T65 model on the same days (exploratory by construction).
py -m src.commands.itch_saving_oot models --source $M/t65-saving-fidelity/models \
    --output-dir $frozen > $frozen/logs/models.log 2>&1
ln -sfn $(pwd)/$test/components $frozen/components
ln -sfn $(pwd)/$test/extras $frozen/extras
py -m src.commands.itch_saving_fresh report --split manifests/itch-split-v1.json \
    --model-pin frozen-t65 --output-dir $frozen "${days[@]}" > $frozen/logs/report.log 2>&1
status "frozen comparison written; done"
