from django.conf import settings
from django.db import models


class UserAccess(models.Model):
    """Per-user access level, managed by superusers in the admin.

    - BLOG_ONLY: may manage blog posts, images and keywords in the admin
    - LLM_ONLY:  may view the LLM page, no blog management
    - BOTH:      both of the above

    The blog itself (reading) is public for everyone.
    Superusers always have full access, regardless of this setting.
    Users without a profile default to no extra access.
    """

    class Level(models.TextChoices):
        BLOG_ONLY = "blog", "Blog management only"
        LLM_ONLY = "llm", "LLM page only"
        BOTH = "both", "Blog management and LLM page"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="access",
    )
    level = models.CharField(
        max_length=10, choices=Level.choices, default=Level.BLOG_ONLY
    )

    class Meta:
        verbose_name = "user access"
        verbose_name_plural = "user accesses"

    def __str__(self):
        return f"{self.user.get_username()}: {self.level}"


def user_can_manage_blog(user) -> bool:
    """May create/edit/delete posts, images and keywords in the admin."""
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    level = UserAccess.objects.filter(user=user).values_list("level", flat=True).first()
    return level in (UserAccess.Level.BLOG_ONLY, UserAccess.Level.BOTH)


def user_can_access_llm(user) -> bool:
    """May view the proxied LLM page."""
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    level = UserAccess.objects.filter(user=user).values_list("level", flat=True).first()
    return level in (UserAccess.Level.LLM_ONLY, UserAccess.Level.BOTH)
