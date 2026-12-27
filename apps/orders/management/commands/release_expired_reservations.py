"""Management command to release expired 15-minute checkout stock reservations."""

from django.core.management.base import BaseCommand

from apps.orders.services import release_expired_reservations


class Command(BaseCommand):
    help = "Release expired stock reservations and restore available inventory."

    def handle(self, *args, **options):
        released = release_expired_reservations()
        self.stdout.write(self.style.SUCCESS(f"Released {released} expired stock reservation(s)."))
