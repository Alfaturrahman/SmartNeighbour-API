from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views
from . import plain_views
from .billing import FeeTypeViewSet, FeeInvoiceViewSet, FeePaymentViewSet
from .cash import StaffViewSet, CashAccountViewSet, CashTransactionViewSet
from .letters import LetterViewSet
from .inventory import AssetViewSet, LoanViewSet, MaintenanceViewSet
from .events import EventViewSet
from .dashboard import dashboard_summary
from .attachments import attachments, attachment_download
from .movements import MovementViewSet

# Router buat auto-generate URL patterns untuk ViewSets (CRUD endpoints)
router = DefaultRouter()
router.register(r'users', views.UserViewSet)
router.register(r'rw', views.RWViewSet)
router.register(r'rt', views.RTViewSet)
router.register(r'houses', views.HouseViewSet)
router.register(r'families', views.FamilyViewSet)
router.register(r'fee-types', FeeTypeViewSet)
router.register(r'fee-invoices', FeeInvoiceViewSet)
router.register(r'fee-payments', FeePaymentViewSet)
router.register(r'rt-staff', StaffViewSet)
router.register(r'cash-accounts', CashAccountViewSet)
router.register(r'cash-transactions', CashTransactionViewSet)
router.register(r'letter-requests', LetterViewSet)
router.register(r'assets', AssetViewSet)
router.register(r'asset-loans', LoanViewSet)
router.register(r'asset-maintenance', MaintenanceViewSet)
router.register(r'community-events', EventViewSet)
router.register(r'resident-movements', MovementViewSet)
router.register(r'residents', views.ResidentViewSet)
router.register(r'feedbacks', views.FeedbackViewSet)
router.register(r'announcements', views.AnnouncementViewSet)
router.register(r'security-schedules', views.SecurityScheduleViewSet)
router.register(r'security-personnel', views.SecurityPersonnelViewSet)

urlpatterns = [
    path('public/rt/<int:rt_id>/', views.registration_rt, name='registration-rt'),
    path('public/rt/<int:rt_id>/register/', views.register_resident, name='register-resident'),
    path('registration-requests/', views.registration_requests, name='registration-requests'),
    # Auth endpoints: login, refresh token, get current user, verify token
    path('auth/login/', views.login_view, name='login'),
    path('auth/refresh/', views.refresh_token_view, name='refresh-token'),
    path('auth/me/', views.current_user, name='current-user'),
    path('auth/change-password/', views.change_password, name='change-password'),
    path('auth/verify/', views.verify_token, name='verify-token'),
    path('auth/test/', plain_views.verify_token_plain, name='test-plain'),
    path('dashboard-summary/', dashboard_summary, name='dashboard-summary'),
    path('attachments/<str:kind>/<int:pk>/', attachments, name='attachments'),
    path('attachments/<str:kind>/<int:pk>/<int:attachment_id>/', attachment_download, name='attachment-download'),
    path('imports/<str:kind>/', views.import_master_data, name='import-master-data'),
    path('', include(router.urls)),
]
