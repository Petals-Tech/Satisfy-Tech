from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
# Import your view (adjust 'your_app' to your actual app name)
#from app.views import custom_500_error



urlpatterns = [
    
    path("", include(("app.urls", "app"), namespace="inventory")),
    path('access/', include('access.urls')),
    #path('dashboard/', include('dashboard.urls')),
    path('admin/', admin.site.urls),
  
]
# Tell Django to use your custom view for 500 errors
#handler500 = 'app.views.custom_500_error'

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL,document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL,document_root=settings.MEDIA_ROOT)

