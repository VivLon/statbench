# Image for `statbench run --sandbox docker`: the python tool runs here with no network.
# Build once:  docker build -t statbench-sandbox statbench/sandbox
FROM python:3.12-slim
RUN pip install --no-cache-dir pandas numpy scipy statsmodels
WORKDIR /work
