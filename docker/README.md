# Container notes

The root `Dockerfile` builds the S5 solver on a pinned Python 3.12 base image.
The image installs the package and its Python dependencies from `pyproject.toml`.

Example usage with Compose:

```bash
docker-compose run --rm s5 python3 s5_solver_dcc.py -i "E E x"
```

`data/` is mounted read-only at `/data`; `results/` is writable at `/results`.

## Cheetah 2.0 image

Cheetah 2.0 is a legacy binary linked against `libpython2.7.so.1.0`, so it uses a
separate pinned image based on `python:2.7.18-buster` (with the manifest version
and binary checksum recorded in `bench/cheetah_variants/v2.0.json`).

Build the image:

```bash
docker build -f docker/cheetah/Dockerfile -t s5-cheetah:2.0 .
```

The binary is not stored in the repository. Mount the directory that contains
`Cheetah2.0` at `/opt/cheetah`:

```bash
docker run --rm \
  -v /path/to/S5Cheetah2.0_bin:/opt/cheetah:ro \
  -v "$PWD/data/formulas:/data:ro" \
  s5-cheetah:2.0 /data/sample.intohylo
```

Run the comparison from host Python while delegating only Cheetah to the image:

```bash
python3 -m bench.cheetah \
  --folder data/formulas/cheetah \
  --cheetah-bin /path/to/S5Cheetah2.0_bin \
  --cheetah-docker-image s5-cheetah:2.0 \
  --variant default --variant model \
  --output results/raw/cheetah_vs_s5.csv --resume
```

Or use the Compose profile:

```bash
CHEETAH_BIN_DIR=/path/to/S5Cheetah2.0_bin \
  docker-compose --profile cheetah run --rm cheetah /data/formulas/example.intohylo
```

On the host, the runner can also execute Cheetah directly. In that case provide
`--ld-library-path /path/to/python2.7/lib`.
