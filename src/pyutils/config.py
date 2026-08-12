import sys
import configparser
from dynaconf import Dynaconf
import logging
import os

# Do not configure the logging here. An import must not change the
# logging setup of the application.
logger = logging.getLogger(__name__)

class Config:
    _file = None
    _config = None
    scope = None


    def __init__(self, scope):
        self._set_config_file()
        self.parse()
        self.set_scope(scope)


    def _set_config_file(self):
        self._file = os.environ.get('CONFIG_FILE', sys.path[0] + "/config.yml")


    def set_scope(self, scope):
        self.scope = "".join("_" + c.lower() if c.isupper() else c for c in scope).strip('_').replace('._', '.')


    def parse(self):
        self._config = Dynaconf(
            settings_files=['config.yml']
        )


    def get(self, param, default=None):

        # Environment variables are strings: an empty value means "unset".
        env_configs = [
            os.environ.get(f'{self.scope.upper()}_{param.upper()}'),
            os.environ.get(param.upper()),
        ]
        # File values are typed by YAML: only a missing key (None) falls
        # through, so bare false / 0 / '' / [] are honored as-is.
        file_configs = [
            self._config.get(self.scope, {}).setdefault(param, None),
            self._config.get('global', {}).setdefault(param, None)
        ]

        for cfg in env_configs:
            if cfg:
                return cfg
        for cfg in file_configs:
            if cfg is not None:
                return cfg

        if default is None:
            raise KeyError(f'{param} is not defined in configuration.')

        return default


    @property
    def dry_run(self):
        return self.get_global_flag('DRY_RUN')


    @property
    def debug(self):
        return self.get_global_flag('DEBUG')


    def get_global_flag(self, flag):
        flag = flag.replace('-', '_')
        # Env vars are conventionally uppercase, YAML keys lowercase: check
        # both spellings (get() uppercases the env lookups itself).
        value = self.get(flag.upper(), self.get(flag.lower(), 'False'))
        # str() so both bare YAML booleans and string values are accepted.
        return str(value).strip().lower() in ('true', '1', 't')


    def get_paths(self, param, default=None):
        """
        Get a path configuration value and normalize it to a list.
        Supports both single string paths and lists of paths.

        Args:
            param: The path parameter name
            default: Default value if not found

        Returns:
            List of paths (even if single path was configured)
        """
        value = self.get(param, default)
        if value is None:
            return []
        if isinstance(value, list):
            return value
        return [value]
