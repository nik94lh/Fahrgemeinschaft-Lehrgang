from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class WorkspaceRightsMigrationTests(TransactionTestCase):
    before = [("accounts", "0009_workspace_settings_permissions")]
    after = [("accounts", "0010_workspace_action_permissions")]

    def setUp(self):
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))
        apps = executor.migrate(self.before).apps
        self.users = apps.get_model("auth", "User").objects
        self.groups = apps.get_model("auth", "Group").objects
        self.permissions = apps.get_model("auth", "Permission").objects.filter(
            content_type__app_label="accounts", content_type__model="workspaceaccess",
        )

    def member(self, username, *rights):
        user = self.users.create(username=username)
        user.user_permissions.add(*(self.permissions.get(codename=code) for code in rights))
        return user

    def assert_rights(self, user, *expected):
        self.assertSetEqual(set(user.user_permissions.values_list("codename", flat=True)), set(expected))

    def test_only_direct_grants_are_preserved_and_revoked_actions_stay_revoked_on_downgrade(self):
        readonly = self.member("lesend", "edit_overview", "view_calendar", "edit_calendar")
        booking = self.member("buchung", "edit_bookings")
        rides = self.member("fahrt", "edit_rides")
        legacy = self.member("gruppe", "view_rides")
        group = self.groups.create(name="Altbestand")
        group.permissions.add(self.permissions.get(codename="edit_rides"))
        legacy.groups.add(group)

        MigrationExecutor(connection).migrate(self.after)
        status = "view_system_status"
        self.assertFalse(self.permissions.filter(codename__in=("edit_overview", "edit_calendar")).exists())
        self.assert_rights(readonly, "view_overview", "view_calendar", status)
        self.assert_rights(booking, "edit_bookings", "delete_bookings", status)
        self.assert_rights(rides, "edit_rides", "delete_rides", "send_ride_mail", "start_ride_inquiry", status)
        self.assert_rights(legacy, "view_rides", status)
        self.assertEqual(list(group.permissions.values_list("codename", flat=True)), ["edit_rides"])
        self.assertFalse(self.users.filter(is_superuser=True).exists())
        self.assert_rights(self.member("neues-konto"))

        booking.user_permissions.remove(self.permissions.get(codename="delete_bookings"))
        rides.user_permissions.remove(self.permissions.get(codename="send_ride_mail"))
        complete = self.member("vollstaendig", "edit_bookings", "delete_bookings")
        MigrationExecutor(connection).migrate(self.before)
        self.assert_rights(readonly, "view_overview", "view_calendar")
        self.assert_rights(booking, "view_bookings")
        self.assert_rights(rides, "view_rides")
        self.assert_rights(complete, "edit_bookings")
        self.assertTrue(self.permissions.filter(codename="edit_overview").exists())
        self.assertFalse(self.permissions.filter(codename=status).exists())

    def test_before_django_has_created_the_workspace_permissions(self):
        self.permissions.delete()
        existing = self.member("ohne-bereich")
        MigrationExecutor(connection).migrate(self.after)
        self.assert_rights(existing, "view_system_status")
