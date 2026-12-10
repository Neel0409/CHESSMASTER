from django.core.management.base import BaseCommand

from multiplayer.services import expire_stale_rooms


class Command(BaseCommand):
    help = "Expire unused waiting chess rooms and pending invitations older than ROOM_EXPIRATION_MINUTES."

    def handle(self, *args, **options):
        count = expire_stale_rooms(force=True)
        self.stdout.write(self.style.SUCCESS(f"Expired {count} stale waiting room(s)."))
