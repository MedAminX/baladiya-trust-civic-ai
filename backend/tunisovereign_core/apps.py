from django.apps import AppConfig


class TunisovereignCoreConfig(AppConfig):

    default_auto_field = "django.db.models.BigAutoField"
    name = "tunisovereign_core"
    verbose_name = "Baladiya-Trust Core (Track 4)"

    def ready(self):
        from . import realtime
        from . import n8n_notifications