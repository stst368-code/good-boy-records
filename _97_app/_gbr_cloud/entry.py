from workers import asgi
from _gbr_cloud.api import create_app
from _gbr_cloud.core import CloudStudio
from _gbr_cloud.runtime import Database,Objects
from _gbr_cloud.research import publish

app=create_app()
class Default(asgi.entrypoint(app)):
    async def scheduled(self,controller):
        studio=CloudStudio(Database(self.env.DB),Objects(self.env.PRIVATE),Objects(self.env.PUBLIC))
        await publish(studio,only_changed=True)
