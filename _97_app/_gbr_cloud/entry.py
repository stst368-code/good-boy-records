from workers import asgi
from _gbr_cloud.api import create_app

app=create_app()
Default=asgi.entrypoint(app)
