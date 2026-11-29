from django.urls import path

from llm import views

app_name = "llm"

urlpatterns = [
    path("", views.llm_proxy, name="llm-home"),
    path("<path:remainder>", views.llm_proxy, name="llm-proxy"),
]
