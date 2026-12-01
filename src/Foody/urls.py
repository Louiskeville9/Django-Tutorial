"""
URL configuration for Foody project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path

# Import views from views.py
from .views import home_page_view, login_page_view, signup_page_view, recipe_page_view, scan_receipt_page_view, view_pantry_page_view

# Path appended to url, page view
urlpatterns = [
    path("", login_page_view, name="login"), # Index page - path is ""
    path("signup/", signup_page_view, name="signup"),
    path("hello-world/", home_page_view, name="home"),
    path("recipes/", recipe_page_view, name="recipes"),
    path("scan/", scan_receipt_page_view, name="scan"),
    path("pantry/", view_pantry_page_view, name="pantry"),
    path("admin/", admin.site.urls),
]
