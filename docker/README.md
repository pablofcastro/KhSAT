# Container notes

The root `Dockerfile` builds the KhSAT solver on a pinned Python 3.12 base image.
The image installs the package and its Python dependencies from `pyproject.toml`.

Example usage with Compose:

```bash
docker-compose run --rm khsat python3 s5_solver_dcc.py -i "E E x"
```

`data/` is mounted read-only at `/data`; `results/` is writable at `/results`.

## Cheetah 2.0 image

Cheetah 2.0 is a legacy binary linked against `libpython2.7.so.1.0`, so it uses a
separate pinned image based on `python:2.7.18-buster` (with the manifest version
and binary checksum recorded in `bench/cheetah_variants/v2.0.json`).

Build the image:

```bash
docker build -f docker/cheetah/Dockerfile -t khsat-cheetah:2.0 .
```

The binary is not stored in the repository. Mount the directory that contains
`Cheetah2.0`, `rc2.py`, and the PySAT files at `/opt/cheetah`:

```bash
docker run --rm \
  -v /path/to/S5Cheetah2.0_bin:/opt/cheetah:ro \
  -v "$PWD/data/formulas:/data:ro" \
  khsat-cheetah:2.0 /data/sample.intohylo
```

The image sets `WORKDIR /opt/cheetah`, so relative helper files such as `rc2.py`
remain available for the `minimal-4` mode.

Run the comparison from host Python while delegating only Cheetah to the image:

```bash
python3 -m bench.cheetah \
  --folder data/formulas/cheetah \
  --cheetah-bin /path/to/S5Cheetah2.0_bin \
  --cheetah-docker-image khsat-cheetah:2.0 \
  --variant default --variant model \
  --output results/raw/cheetah_vs_khsat.csv --resume
```

Or use the Compose profile:

```bash
CHEETAH_BIN_DIR=/path/to/S5Cheetah2.0_bin \
  docker-compose --profile cheetah run --rm cheetah /data/formulas/example.intohylo
```

On the host, the runner can also execute Cheetah directly. In that case provide
`--ld-library-path /path/to/python2.7/lib`; for `minimal-4` also provide
`--python2-bin /path/to/python2.7/bin/python2.7`.
