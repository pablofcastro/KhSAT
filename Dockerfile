FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY khsat ./khsat
COPY s5_solver_dcc.py s5_solver.py ./
RUN pip install --no-cache-dir .

COPY bench ./bench
COPY tests ./tests

CMD ["python3", "s5_solver_dcc.py", "--help"]
