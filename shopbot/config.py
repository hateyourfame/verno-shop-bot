from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    bot_token: str = ''
    admin_ids: str = ''
    database_url: str = 'sqlite+aiosqlite:///./shopbot.db'
    api_key: str = ''

    @property
    def admins(self):
        return {int(x.strip()) for x in self.admin_ids.split(',') if x.strip().isdigit()}

settings = Settings()
