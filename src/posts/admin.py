from django.contrib import admin

from llm.models import user_can_manage_blog
from posts.models import BlogImage, Keyword, Post


class BlogManagedAdmin(admin.ModelAdmin):
    """ModelAdmin that requires the 'blog' access level (or superuser)."""

    def _has_blog_access(self, request):
        return user_can_manage_blog(request.user)

    def has_module_permission(self, request):
        # Hides the section from the admin index for users without access
        return self._has_blog_access(request)

    def has_view_permission(self, request, obj=None):
        return self._has_blog_access(request)

    def has_add_permission(self, request):
        return self._has_blog_access(request)

    def has_change_permission(self, request, obj=None):
        return self._has_blog_access(request)

    def has_delete_permission(self, request, obj=None):
        return self._has_blog_access(request)


@admin.register(Post)
class PostAdmin(BlogManagedAdmin):
    list_display = ("title", "created_at")
    filter_horizontal = ("keywords",)  # Enables a multi-select UI for keywords


@admin.register(Keyword)
class KeywordAdmin(BlogManagedAdmin):
    list_display = ("name",)


@admin.register(BlogImage)
class BlogImageAdmin(BlogManagedAdmin):
    list_display = ("id", "image", "alt_text")
