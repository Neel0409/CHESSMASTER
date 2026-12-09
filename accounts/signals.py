from django.contrib.auth import get_user_model
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import PlayerStatistics, UserProfile

User = get_user_model()


@receiver(post_save, sender=User)
def create_user_profile_and_stats(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(user=instance)
        PlayerStatistics.objects.get_or_create(user=instance)
