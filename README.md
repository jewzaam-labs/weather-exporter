# weather-exporter

Export metrics based on configured weather sources.  Supported sources:
* openweathermap
* weather.gov

# Setup

## Dependencies

Install:
* python
* pip
* git

## Clone Source

```shell
git clone https://github.com/jewzaam/weather-exporter
```

## Python requirements

```shell
make install-dev
```

Creates `.venv` and installs the package plus dev extras from `pyproject.toml`.
`git` is required because `metrics-utility` is a VCS dependency.

## config.yaml

You can name the file whatever you want, but this document assumes **config.yaml**.

An example configuration is included here with some fields redacted.  Please supply your values for:
* OPENWEATHERMAP_API_KEY
* WEATHERGOV_AGENT
* LATITUDE
* LONGITUDE

**OPTIONAL** For dynamic forecasts create:
* `prometheus` - how to query for dynamic locations (based on telescope lat/long)
* `dynamic_sites` - for what weather sources to use and other configurations

```yaml
metrics:
  port: 8011
service:
  host: "127.0.0.1"
  port: 9213
prometheus:
  username: ${PROMETHEUS_USERNAME}
  password: ${PROMETHEUS_PASSWORD}
  host: ${PROMETHEUS_HOST}
  port: ${PROMETHEUS_PORT}
  query: alpaca_telescope_sitelatitude
dynamic_sites:
  location_round: 2 # round location precision to reduce number of dynamic sites
  sources:
  - name: weathergov
    refresh_frequency_seconds: 300
  - name: openweathermap
    refresh_frequency_seconds: 300
degrees_to_astronomical_sunrise: 20
degrees_to_astronomical_sunset: 20
sources:
  openweathermap:
    parameters: # passed to weather-service as query params, except `apikey`
      apikey: ${OPENWEATHERMAP_API_KEY}
  weathergov:
    parameters: # passed to weather-service as query params
      agent: ${WEATHERGOV_AGENT}
sites:
  - name: Main Site
    latitude: ${LATITUDE}
    longitude: ${LONGITUDE}
    sources:
      - name: openweathermap
        refresh_frequency_seconds: 300 # openweathermap free api has a limit of 1000 calls a day, this will consume 288
      - name: weathergov
        refresh_frequency_seconds: 300 # just match openweathermap
```

### Environment

`${...}` placeholders in the config file are expanded from the environment at
startup, so secrets stay out of the file (and out of a Kubernetes ConfigMap).

| Env var | Purpose |
|---------|---------|
| `WEATHER_API_KEY` | gate key sent as `X-Api-Key` on every weather-service call. Required — weather-service fails closed and 401s without it |
| `OPENWEATHERMAP_API_KEY` | caller's OpenWeatherMap key. Sent as the `X-OpenWeatherMap-Key` header, never in the URL |
| `WEATHERGOV_AGENT` | contact address weather.gov asks callers to identify themselves with |

An unset variable is left literal rather than blanked, so the upstream call
fails loudly instead of silently querying with an empty key.

### Config Details

Keys the exporter reads (anything else in the file is ignored):

* `metrics.port` - port the Prometheus metrics endpoint listens on
* `service.host`, `service.port` - weather-service. Requests use plain `http://` and carry the gate key and the OpenWeatherMap key in headers, so keep this on loopback or a trusted network
* `sources.<name>.parameters` - query parameters passed to weather-service for that source; `apikey` is sent as the `X-OpenWeatherMap-Key` header instead of in the URL
* `sites[]` - each with `name`, `latitude`, `longitude` and `sources[]`; every entry in `sources[]` has a `name` (a key under `sources`) and `refresh_frequency_seconds`
* `prometheus` - optional, `host`, `port`, `username`, `password`, `query` for finding dynamic locations
* `dynamic_sites` - optional, `location_round` (decimal places) and `sources[]` (same shape as above)

Metrics are exported per site and source. `weather_error_total` counts failed polls.

### API Key: openweathermap

1. Login at https://home.openweathermap.org/ 
1. Go to "API keys" (tab)
1. Create or use an existing key

This is your API key.

### Agent: weathergov

They want an email address or website I think so they can contact you if needed.

# Installation

## Container

```shell
make build-image                                  # weather-exporter:<pyproject version>
export WEATHER_API_KEY=...                        # keep keys out of the command line
make run-image CONFIG_FILE=config.yaml
make push-image                                   # :<version> and :latest to ghcr.io/jewzaam
```

`build-image` uses docker, falling back to podman. CI (`.github/workflows/image.yml`)
publishes `ghcr.io/jewzaam/weather-exporter:<commit sha>` and `:<pyproject version>` on merge to main;
pull requests only build. Deploy by the digest in the job summary
(`Deploy ghcr.io/jewzaam/weather-exporter@sha256:...`), not by tag. `push-image` is a manual
fallback and needs a classic PAT with `write:packages`:
`echo "$GHCR_PAT" | podman login ghcr.io -u jewzaam --password-stdin`.

The image reads its config from `/etc/weather-exporter/config.yaml` (mount it)
and exposes metrics on `8011`. Deployed to k3s by
[`jewzaam/setup-k3s`](https://github.com/jewzaam/setup-k3s) under `gitops/apps/weather/`.

## Linux Service

Install the service by setting up some env vars then copying the systemd template with those vars, start the service, and enable the service.

`PYTHON` must be an interpreter that has the dependencies installed (`make install`
puts them in `.venv`, so `PYTHON=$REPO_BASE_DIR/.venv/bin/python`). The unit runs
`python -m weather_exporter` from `$REPO_BASE_DIR`, so the package itself resolves
from the working directory.

The secrets from [Environment](#environment) go in `$REPO_BASE_DIR/weather-exporter.env`
(gitignored), which the unit loads with `EnvironmentFile=`. The unit refuses to
start if the file is missing.

```shell
cp weather-exporter.env.example weather-exporter.env
chmod 600 weather-exporter.env
# fill in the values
```

```shell
export REPO_BASE_DIR=~/weather-exporter
export PORT=8011
export CONFIG=$REPO_BASE_DIR/config.yaml
export PYTHON=$REPO_BASE_DIR/.venv/bin/python

cat $REPO_BASE_DIR/src/systemd/weather-exporter.service | envsubst > /tmp/weather-exporter.service
sudo mv /tmp/weather-exporter.service /etc/systemd/system/weather-exporter.service

unset REPO_BASE_DIR
unset PORT
unset CONFIG
unset PYTHON

sudo systemctl daemon-reload
sudo systemctl start weather-exporter.service
sudo systemctl enable weather-exporter.service
```

### Upgrading a unit from before 2026-09-07

1. `ExecStart`: `src/py/weather-exporter.py` no longer exists. Run `-m weather_exporter` instead, with `WorkingDirectory` still the repo root.
1. Interpreter: `requirements.txt` is gone. `make install PY_SYS=python3.11` (any Python >= 3.11) creates `.venv`; point `ExecStart` at `.venv/bin/python`.
1. `WEATHER_API_KEY`: new and required. weather-service now 401s every poll without it, and the exporter only shows that as `weather_error_total` climbing. Add the `EnvironmentFile=` line from `src/systemd/weather-exporter.service`.
1. `config.yaml`: no change required. Literal values still work; `${VAR}` placeholders are now expanded from the unit's environment, so keys can move into the env file.

# Verify

## Metrics 
Check the metrics are exported on the port you specified.

# Develop

```shell
make check   # format check, lint, tests, coverage (default target)
make format  # auto-format with black
make help    # list every target
```

## Tests

| File | Pins |
|------|------|
| `tests/test_update_metrics.py` | the forecast-key to metric-name-and-label mapping, which is the whole behaviour of `update_metrics` |
| `tests/test_watch_weather_source.py` | how the exporter calls weather-service: gate key header, upstream key kept out of the URL, request timeout, thread naming, per-site metric caches |
| `tests/test_main.py` | config to thread wiring, `${...}` expansion, and that `python -m weather_exporter` still resolves |
| `tests/test_dynamic_sites.py` | the Prometheus-driven dynamic site loop: spawn once per host, drop hosts that stopped reporting, survive a failed query |

Every assertion in `test_watch_weather_source.py` failed against the code as it
stood before 2026-09-07, and none of those breakages were visible in the metrics.
