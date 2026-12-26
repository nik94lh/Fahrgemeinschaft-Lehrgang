from uuid import uuid4

from django.conf import settings
from django.core.validators import MaxValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower, Trim
from django.utils import timezone

from mailimport.email_address import normalize_contact_email


class School(models.TextChoices):
    WUERZBURG = "wuerzburg", "SFS Würzburg"
    REGENSBURG = "regensburg", "SFS Regensburg"
    GERETSRIED = "geretsried", "SFS Geretsried"
    ONLINE = "online", "Online"


IN_PERSON_SCHOOL_CHOICES = [choice for choice in School.choices if choice[0] != School.ONLINE]
DEFAULT_RIDE_LEAD_DAYS = 14
MAX_RIDE_LEAD_DAYS = 365
DEFAULT_REMINDER_DAYS = 3


class BookingStatus(models.TextChoices):
    APPROVED = "approved", "Genehmigt"
    AWAITING_CONFIRMATION = "awaiting_confirmation", "Bestätigung ausstehend"
    CONFIRMED = "confirmed", "Bestätigt"
    REASSIGNED = "reassigned", "Umgemeldet"
    CANCELLED = "cancelled", "Storniert"
    COMPLETED = "completed", "Abgeschlossen"
    NEEDS_REVIEW = "needs_review", "Klärungsbedarf"


class FireBrigade(models.Model):
    name = models.CharField(max_length=160)
    municipality = models.CharField(max_length=120)
    district = models.CharField(max_length=120, blank=True)
    address = models.CharField(max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(latitude__isnull=True, longitude__isnull=True)
                | Q(
                    latitude__isnull=False,
                    longitude__isnull=False,
                    latitude__gte=-90,
                    latitude__lte=90,
                    longitude__gte=-180,
                    longitude__lte=180,
                ),
                name="bookings_fire_brigade_valid_coordinates",
            ),
        ]

    def __str__(self):
        return self.name


class Participant(models.Model):
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True, default="", db_default="")
    home_brigade = models.ForeignKey(
        FireBrigade,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="participants",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower(Trim("email")),
                condition=~Q(email=""),
                name="bookings_participant_unique_email",
            ),
        ]

    @staticmethod
    def normalize_email(email: str) -> str:
        if not email:
            return ""
        normalized = normalize_contact_email(email)
        if normalized is None:
            raise ValueError("Gib eine gültige E-Mail-Adresse ein.")
        return normalized

    def save(self, *args, **kwargs):
        self.email = self.normalize_email(self.email)
        return super().save(*args, **kwargs)


class Course(models.Model):
    name = models.CharField(max_length=200)

    def __str__(self):
        return self.name


class CourseSession(models.Model):
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="sessions")
    school = models.CharField(max_length=16, choices=School.choices)
    is_online = models.BooleanField(default=False, db_default=False)
    is_test = models.BooleanField(default=False, db_default=False)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__gt=F("starts_at")),
                name="bookings_course_session_end_after_start",
            ),
        ]
        indexes = [models.Index(fields=["school", "starts_at"], name="bookings_session_school_time")]

    def get_venue_display(self):
        school = self.get_school_display()
        if self.is_online and self.school != School.ONLINE:
            return f"Online · {school}"
        return school


class CourseSeat(models.Model):
    session = models.ForeignKey(CourseSession, on_delete=models.PROTECT, related_name="seats")
    participant = models.ForeignKey(
        Participant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="seats",
    )
    external_reference = models.CharField(max_length=120, blank=True)
    status = models.CharField(
        max_length=24,
        choices=BookingStatus.choices,
        default=BookingStatus.NEEDS_REVIEW,
    )
    confirmation_deadline = models.DateField(null=True, blank=True)
    is_test = models.BooleanField(default=False, db_default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["is_test", "external_reference"],
                condition=~Q(external_reference=""),
                name="bookings_seat_unique_ref_by_mode",
            ),
        ]


class EmailEvent(models.Model):
    class Kind(models.TextChoices):
        APPROVAL = "approval", "Genehmigung"
        INVITATION = "invitation", "Einladung"
        CONFIRMATION_REQUEST = "confirmation_request", "Bestätigungsaufforderung"
        CONFIRMATION = "confirmation", "Teilnahmebestätigung"
        REASSIGNMENT = "reassignment", "Ummeldung"
        CANCELLATION = "cancellation", "Stornierung"
        AUTOMATIC_CANCELLATION = "automatic_cancellation", "Automatische Stornierung"
        SCHEDULE_CHANGE = "schedule_change", "Terminänderung"
        REMINDER = "reminder", "Erinnerung"
        UNKNOWN = "unknown", "Unbekannt"

    class State(models.TextChoices):
        PENDING = "pending", "Offen"
        APPLIED = "applied", "Verarbeitet"
        NEEDS_REVIEW = "needs_review", "Klärungsbedarf"
        FAILED = "failed", "Fehler"
        REVIEWED = "reviewed", "Geklärt"
        DISMISSED = "dismissed", "Verworfen"

    class ReviewReason(models.TextChoices):
        UNKNOWN = "", "Grund nicht erfasst"
        UNRECOGNIZED_TYPE = "unrecognized_type", "E-Mail-Typ konnte nicht bestimmt werden"
        UNSUPPORTED_TYPE = "unsupported_type", "E-Mail-Typ wird manuell geprüft"
        REASSIGNMENT = "reassignment", "Ummeldung manuell zuordnen"
        SCHEDULE_CHANGE = "schedule_change", "Terminänderung manuell prüfen"
        INVALID_REFERENCE = "invalid_reference", "Buchungsreferenz ist ungültig oder mehrdeutig"
        PARTICIPANT_UNCLEAR = "participant_unclear", "Teilnehmerangabe fehlt oder ist mehrdeutig"
        COURSE_UNCLEAR = "course_unclear", "Lehrgangsangabe fehlt oder ist mehrdeutig"
        SCHOOL_UNCLEAR = "school_unclear", "Schulungsort fehlt oder ist mehrdeutig"
        PERIOD_UNCLEAR = "period_unclear", "Lehrgangszeitraum fehlt oder ist ungültig"
        REFERENCE_MISMATCH = "reference_mismatch", "Buchungsreferenz widerspricht der Zuordnung"
        MULTIPLE_SESSIONS = "multiple_sessions", "Mehrere passende Lehrgangstermine"
        MULTIPLE_SEATS = "multiple_seats", "Mehrere passende Lehrgangsplätze"
        MULTIPLE_COURSES = "multiple_courses", "Mehrere passende Lehrgänge"
        PREVIOUS_PARTICIPANT = "previous_participant", "Teilnehmer steht in der Buchungshistorie"
        PREVIOUS_BOOKING_DATA = "previous_booking_data", "Die Mail enthält frühere Buchungsangaben"
        NO_MATCHING_BOOKING = "no_matching_booking", "Kein passender Lehrgangsplatz vorhanden"
        EVENT_ORDER_UNCLEAR = "event_order_unclear", "Reihenfolge der Statusmeldungen ist unklar"
        PROTECTED_STATUS = "protected_status", "Vorhandener Buchungsstatus erfordert manuelle Prüfung"
        PARTICIPANT_EMAIL_CONFLICT = (
            "participant_email_conflict", "Teilnehmername und E-Mail-Adresse widersprechen einer bestehenden Zuordnung",
        )
        PARTICIPANT_IDENTITY_UNCLEAR = (
            "participant_identity_unclear", "Teilnehmerprofil kann nicht eindeutig zugeordnet werden",
        )

    class ReviewResolution(models.TextChoices):
        LINKED = "linked", "Einem Lehrgangsplatz zugeordnet"
        ADDRESS_KEPT = "address_kept", "Gespeicherte Adresse beibehalten"
        BOOKING_DELETED = "booking_deleted", "Zugeordnete Buchung gelöscht"
        CANCELLED = "cancelled", "Stornierung in BMS übernommen"
        RECONFIRMED = "reconfirmed", "Buchung erneut bestätigt"
        REASSIGNED = "reassigned", "Ummeldung in BMS übernommen"
        DUPLICATE = "duplicate", "Doppelter Vorgang"
        INCOMPLETE = "incomplete", "Angaben reichen für die Zuordnung nicht aus"
        NOT_RELEVANT = "not_relevant", "Für BMS nicht relevant"

    sha256 = models.CharField(
        max_length=64,
        unique=True,
        validators=[RegexValidator(r"\A[0-9a-f]{64}\Z", "Ein SHA-256-Fingerabdruck wird benötigt.")],
    )
    kind = models.CharField(max_length=24, choices=Kind.choices, default=Kind.UNKNOWN)
    state = models.CharField(max_length=16, choices=State.choices, default=State.PENDING)
    seat = models.ForeignKey(
        CourseSeat,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="email_events",
    )
    processed_participant = models.ForeignKey(
        Participant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="processed_email_events",
    )
    occurred_at = models.DateTimeField(null=True, blank=True)
    imported_at = models.DateTimeField(auto_now_add=True)
    review_reason = models.CharField(max_length=32, choices=ReviewReason.choices, blank=True)
    review_context = models.JSONField(default=dict, db_default={})
    review_deferred_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_resolution = models.CharField(max_length=16, choices=ReviewResolution.choices, blank=True)


class BookingHistory(models.Model):
    seat = models.ForeignKey(CourseSeat, on_delete=models.CASCADE, related_name="history")
    previous_session = models.ForeignKey(CourseSession, on_delete=models.SET_NULL, null=True, blank=True)
    previous_name = models.CharField(max_length=200, blank=True, default="", db_default="")
    edited_fields = models.JSONField(default=list, db_default=[], blank=True)
    previous_participant = models.ForeignKey(
        Participant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="previous_bookings",
    )
    participant = models.ForeignKey(
        Participant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_history",
    )
    previous_status = models.CharField(max_length=24, choices=BookingStatus.choices, blank=True)
    status = models.CharField(max_length=24, choices=BookingStatus.choices)
    profile_linked = models.BooleanField(default=False, db_default=False)
    source_event = models.ForeignKey(
        EmailEvent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="booking_changes",
    )
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["recorded_at", "pk"]


class Carpool(models.Model):
    class Direction(models.TextChoices):
        OUTBOUND = "outbound", "Hinfahrt"
        RETURN = "return", "Rückfahrt"

    school = models.CharField(max_length=16, choices=IN_PERSON_SCHOOL_CHOICES)
    direction = models.CharField(max_length=8, choices=Direction.choices)
    travel_at = models.DateTimeField(null=True, blank=True)


class RideConfiguration(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    lead_days = models.PositiveSmallIntegerField(
        default=DEFAULT_RIDE_LEAD_DAYS, validators=[MaxValueValidator(MAX_RIDE_LEAD_DAYS)],
    )
    automatic_inquiries = models.BooleanField(default=False, db_default=False)
    reminders_enabled = models.BooleanField(default=False, db_default=False)
    reminder_after_days = models.PositiveSmallIntegerField(
        default=DEFAULT_REMINDER_DAYS, db_default=DEFAULT_REMINDER_DAYS,
    )
    text_overrides = models.JSONField(default=dict, db_default={}, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="bookings_single_ride_configuration"),
            models.CheckConstraint(
                condition=Q(reminder_after_days__range=(1, MAX_RIDE_LEAD_DAYS)), name="bookings_valid_reminder_days",
            ),
            models.CheckConstraint(
                condition=Q(lead_days__lte=MAX_RIDE_LEAD_DAYS), name="bookings_ride_lead_days_within_limit",
            ),
        ]


class RideCase(models.Model):
    ROUND_TRIP = "roundtrip"

    class Outcome(models.TextChoices):
        OPEN = "0", "Offen"
        CONFIRMED = "1", "Zustande gekommen"
        NOT_TAKEN = "not_taken", "Nicht zustande gekommen"

    class Status(models.TextChoices):
        OPEN = "open", "Offen"
        IN_REVIEW = "in_review", "In Prüfung"
        CLOSED = "closed", "Abgeschlossen"

    # The creation time of proposals predating the activity history is unknown.
    created_at = models.DateTimeField(default=timezone.now, null=True, editable=False)
    match_key = models.CharField(max_length=96, unique=True)
    school = models.CharField(max_length=16, choices=IN_PERSON_SCHOOL_CHOICES)
    direction = models.CharField(max_length=9, choices=[*Carpool.Direction.choices, (ROUND_TRIP, "Hin- und Rückfahrt")])
    travel_date = models.DateField()
    earliest = models.DateTimeField()
    latest = models.DateTimeField()
    departure_time_unknown = models.BooleanField(default=False, db_default=False)
    return_date = models.DateField(null=True, blank=True)
    return_earliest = models.DateTimeField(null=True, blank=True)
    return_latest = models.DateTimeField(null=True, blank=True)
    return_time_unknown = models.BooleanField(default=False, db_default=False)
    seats = models.ManyToManyField(CourseSeat, related_name="ride_cases")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    currently_matches = models.BooleanField(default=True)
    is_test = models.BooleanField(default=False, db_default=False)
    removed_at = models.DateTimeField(null=True, blank=True)
    ride_confirmed_at = models.DateTimeField(null=True, blank=True)
    ride_not_taken_at = models.DateTimeField(null=True, blank=True)

    @property
    def ride_outcome_at(self):
        return self.ride_confirmed_at or self.ride_not_taken_at

    @property
    def ride_outcome(self):
        if self.ride_confirmed_at is not None:
            return self.Outcome.CONFIRMED
        if self.ride_not_taken_at is not None:
            return self.Outcome.NOT_TAKEN
        return self.Outcome.OPEN

    class Meta:
        ordering = ["travel_date", "earliest", "pk"]
        indexes = [models.Index(fields=["currently_matches", "travel_date"], name="bookings_ride_active_day")]
        constraints = [
            models.CheckConstraint(condition=Q(earliest__lte=F("latest")), name="bookings_ride_ordered_times"),
            models.CheckConstraint(
                condition=Q(ride_confirmed_at__isnull=True) | Q(ride_not_taken_at__isnull=True),
                name="bookings_ride_one_outcome",
            ),
            models.CheckConstraint(
                condition=Q(
                    direction="roundtrip",
                    return_date__isnull=False,
                    return_earliest__isnull=False,
                    return_latest__isnull=False,
                    return_earliest__lte=F("return_latest"),
                ) | (
                    ~Q(direction="roundtrip")
                    & Q(return_date__isnull=True, return_earliest__isnull=True, return_latest__isnull=True)
                ),
                name="bookings_ride_return_fields",
            ),
        ]


class RideParticipation(models.Model):
    class Answer(models.TextChoices):
        PENDING = "pending", "Antwort offen"
        YES = "yes", "Positiv"
        NO = "no", "Negativ"

    case = models.ForeignKey(RideCase, on_delete=models.CASCADE, related_name="participation_requests")
    retired_at = models.DateTimeField(null=True, editable=False)
    seat = models.ForeignKey(CourseSeat, on_delete=models.SET_NULL, null=True, blank=True)
    session = models.ForeignKey(CourseSession, on_delete=models.SET_NULL, null=True, blank=True)
    participant = models.ForeignKey(Participant, on_delete=models.CASCADE)
    email = models.EmailField()
    token_seed = models.UUIDField(default=uuid4, unique=True, editable=False)
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    short_token_digest = models.CharField(max_length=64, unique=True, null=True, editable=False)
    legacy_code_redeemed_at = models.DateTimeField(null=True, blank=True, editable=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    answer = models.CharField(max_length=7, choices=Answer.choices, default=Answer.PENDING)
    answered_at = models.DateTimeField(null=True, blank=True)
    consented_at = models.DateTimeField(null=True, blank=True)
    brigade = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=25, blank=True)
    channels = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["case", "participant"], condition=Q(retired_at__isnull=True),
                name="bookings_one_current_ride_reply",
            ),
        ]


class RideReplyEvent(models.Model):
    """Previous answers only. The current reply remains on the participation."""

    participation = models.ForeignKey(RideParticipation, related_name="reply_events", on_delete=models.CASCADE)
    answer = models.CharField(max_length=7, choices=RideParticipation.Answer.choices)
    answered_at = models.DateTimeField()


class RideNotice(models.Model):
    class Kind(models.TextChoices):
        INVITATION = "invitation", "Einladung zur Fahrgemeinschaft"
        REMINDER = "reminder", "Erinnerung an die Fahrgemeinschaft"
        CONTACTS = "contacts", "Kontakte zur Fahrgemeinschaft verfügbar"
        NEW_PEER = "new_peer", "Weitere Zusage zur Fahrgemeinschaft"
        WITHDRAWAL = "withdrawal", "Zusage zur Fahrgemeinschaft zurückgezogen"
        ACCESS = "access", "Neuer Zugangscode zur Fahrgemeinschaft"

    participation = models.ForeignKey(RideParticipation, on_delete=models.CASCADE, related_name="notices")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["participation"], condition=Q(kind="reminder"), name="bookings_one_ride_reminder",
            ),
            models.UniqueConstraint(
                fields=["participation"], condition=Q(kind="access"), name="bookings_one_ride_access_notice",
            ),
        ]


class RideMailDelivery(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Eingeplant"
        SENDING = "sending", "Versand läuft"
        SENT = "sent", "Versendet"
        FAILED = "failed", "Versand fehlgeschlagen"
        CANCELLED = "cancelled", "Versand hinfällig"
        UNCERTAIN = "uncertain", "Versandstatus unklar"

    notice = models.ForeignKey(RideNotice, on_delete=models.CASCADE, related_name="deliveries")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    access_code_digest = models.CharField(max_length=64, unique=True, null=True, editable=False)
    access_code_expires_at = models.DateTimeField(null=True, blank=True, editable=False)
    access_code_redeemed_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["status", "id"], name="bookings_ride_mail_queue")]
        constraints = [
            models.UniqueConstraint(
                fields=["notice"], condition=Q(status__in=("pending", "sending")), name="bookings_one_active_ride_mail",
            ),
        ]


class RideSimulationInvitation(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    respondent = models.PositiveSmallIntegerField()
    token_digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    answered_at = models.DateTimeField(null=True, blank=True)
    interest = models.BooleanField(null=True, blank=True)
    driver = models.BooleanField(null=True, blank=True)
    brigade = models.CharField(max_length=32, blank=True)
    phone = models.CharField(max_length=25, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "respondent"], name="bookings_one_sim_invite_per_respondent"),
            models.CheckConstraint(condition=Q(respondent__range=(1, 3)), name="bookings_known_sim_respondent"),
        ]


class CarpoolMember(models.Model):
    carpool = models.ForeignKey(Carpool, on_delete=models.CASCADE, related_name="members")
    participant = models.ForeignKey(
        Participant,
        on_delete=models.CASCADE,
        related_name="carpool_memberships",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["carpool", "participant"],
                name="bookings_carpool_unique_member",
            ),
        ]


class Consent(models.Model):
    class Purpose(models.TextChoices):
        HOME_BRIGADE_RETENTION = "home_brigade_retention", "Heimatfeuerwehr speichern"
        CONTACT_SHARING = "contact_sharing", "Kontaktdaten zur Fahrgemeinschaft freigeben"

    purpose = models.CharField(max_length=24, choices=Purpose.choices)
    participant = models.ForeignKey(
        Participant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consents",
    )
    member = models.ForeignKey(
        CarpoolMember,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="consents",
    )
    notice_version = models.CharField(max_length=64)
    granted_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    purpose="home_brigade_retention",
                    participant__isnull=False,
                    member__isnull=True,
                )
                | Q(
                    purpose="contact_sharing",
                    participant__isnull=True,
                    member__isnull=False,
                ),
                name="bookings_consent_matches_scope",
            ),
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True) | Q(revoked_at__gte=F("granted_at")),
                name="bookings_consent_revoked_after_grant",
            ),
            models.UniqueConstraint(
                fields=["participant"],
                condition=Q(purpose="home_brigade_retention", revoked_at__isnull=True),
                name="bookings_consent_active_home_brigade",
            ),
            models.UniqueConstraint(
                fields=["member"],
                condition=Q(purpose="contact_sharing", revoked_at__isnull=True),
                name="bookings_consent_active_carpool",
            ),
        ]


class ImportLock(models.Model):
    """A database row that serializes matching when no candidate row exists yet."""

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(pk=1), name="bookings_single_import_lock"),
        ]
