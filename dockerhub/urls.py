"""
URL configuration for dockerhub project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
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
from django.urls import include, path

from core import views
from repositories.registry_bridge import authorize_registry_request
from repositories.registry_token import registry_token

urlpatterns = [
    path('', views.home, name='home'),
    path('', include('accounts.urls')),
    path('repositories/', include('repositories.urls')),
    path('explore/', include('explore.urls')),
    path(
        'official-repositories/',
        include('repositories.official_urls'),
    ),
    path('analytics/', include('analytics.urls')),
    path('admin/', admin.site.urls),
    path('registry/token', registry_token, name='registry_token'),
    path('registry/authorize', authorize_registry_request),
]

handler403 = 'core.views.permission_denied'
handler404 = 'core.views.page_not_found'
handler500 = 'core.views.server_error'
