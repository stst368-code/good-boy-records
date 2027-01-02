from workers import asgi
from _gbr_cloud.api import create_app
from _gbr_cloud.core import CloudStudio
from _gbr_cloud.runtime import Database,Objects
from _gbr_cloud.research import publish

app=create_app()
class Default(asgi.entrypoint(app)):
    async def scheduled(self,controller):
        studio=CloudStudio(Database(self.env.DB),Objects(self.env.PRIVATE),Objects(self.env.PUBLIC))
        try:
            from _gbr_cloud.pending_review import tick as review_tick
            await review_tick(studio,batches=8)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Review worklist maintenance failed; retry next tick')
        from datetime import datetime,timezone
        from _gbr_cloud.archive_optimization import schedule,cleanup,cleanup_alignment_stems
        try:
            from zoneinfo import ZoneInfo
            local=datetime.now(ZoneInfo('Europe/London'))
        except Exception:
            local=datetime.now(timezone.utc)
        try:
            from _gbr_cloud.signal_analysis import schedule as queue_signal
            await queue_signal(studio)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Audio analysis scheduler failed; archive and research continue')
        try:
            await schedule(studio,midnight=local.hour==0)
            await cleanup_alignment_stems(studio)
            await cleanup(studio)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Archive scheduler failed; research publication continues')
        try:
            from _gbr_cloud.catalogue_management import repair_caption_links
            await repair_caption_links(studio,create=True)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Caption link repair failed; research publication continues')
        try:
            from _gbr_cloud.research import refresh_private_projection
            from _gbr_cloud.research_backfill import tick
            backfill=await tick(studio)
            if backfill['state']!='complete':return
            await refresh_private_projection(studio)
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Research cache refresh failed; publication deferred')
            return
        await publish(studio,only_changed=True)
