# pyutils

Shared Python library providing logging and configuration utilities.

## Installation

```bash
pip install git+https://github.com/RomLecat/pyutils.git
```

## Usage

### Log

Wrapper around the standard `logging` module with colored console output.

```python
from pyutils import Log

logger = Log.setup_logging('my_module')
logger.info('Info message')
logger.warning('Warning')
logger.error('Error')
```

Enable debug mode globally:

```python
Log.enable_debug()
```

Levels and colors:

| Level    | Color    |
|----------|----------|
| DEBUG    | Grey     |
| INFO     | Grey     |
| WARNING  | Yellow   |
| ERROR    | Red      |
| CRITICAL | Bold red |

### Config

Configuration manager built on [Dynaconf](https://www.dynaconf.com/), with scope support and environment variable overrides.

```python
from pyutils import Config

config = Config("custom_scope")
db_url = config.get("url")
paths = config.get_paths("directory")
```

#### Configuration file

By default, `Config` loads `config.yml` from the working directory. This path can be overridden via the `CONFIG_FILE` environment variable.

Example `config.yml`:

```yaml
global:
  debug: false
  dry_run: false

my_class:
  foo: bar
```

#### Value resolution

Values are resolved in the following priority order:

1. Environment variable `SCOPE_PARAM` (e.g. `DATABASE_URL`)
2. Environment variable `PARAM` (e.g. `URL`)
3. Scoped key in config file (e.g. `my_class.foo`)
4. Key under the `global` scope in config file
5. Default value (if provided), otherwise `KeyError`

#### Global flags

```python
config.dry_run  # reads DRY_RUN, returns a boolean
config.debug    # reads DEBUG, returns a boolean
```

## Dependencies

- [dynaconf](https://www.dynaconf.com/)
