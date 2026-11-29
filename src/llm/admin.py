from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from llm.models import UserAccess


class UserAccessInline(admin.StackedInline):
    model = UserAccess
    can_delete = False
    verbose_name = "access level"


# Django registers User automatically; extend its admin with the access inline
UserAdmin.inlines = (*UserAdmin.inlines, UserAccessInline)


@admin.register(UserAccess)
class UserAccessAdmin(admin.ModelAdmin):
    list_display = ("user", "level")
    list_filter = ("level",)
    search_fields = ("user__username",)
