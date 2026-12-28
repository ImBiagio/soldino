from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone

from apps.core.methods import normalize_email

# Utenti segnaposto dei posti ancora liberi (ADR 0027): ".invalid" e' riservato
# (RFC 2606), quindi nessun account vero puo' avere quest'email.
PLACEHOLDER_DOMAIN = "posti.invalid"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra):
        if not email:
            raise ValueError("L'email e' obbligatoria.")
        email = normalize_email(email)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email: str, password: str, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("email_verified_at", timezone.now())
        if not extra["is_staff"] or not extra["is_superuser"]:
            raise ValueError("Il superuser deve avere is_staff e is_superuser.")
        return self._create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    display_name = models.CharField(max_length=120, blank=True)
    avatar = models.ImageField(upload_to="avatars/", null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    date_joined = models.DateTimeField(default=timezone.now)
    # L'account unico su cornhub (il ``sub`` dell'id_token, ADR 0021). Nome,
    # email e password vivono li': qui sono una copia aggiornata a ogni login.
    cornhub_sub = models.UUIDField(unique=True, null=True, blank=True, editable=False)
    # Ordine delle voci di navigazione scelto dall'utente (chiavi delle sezioni
    # del frontend). Vuoto = ordine predefinito; le voci che mancano vanno in coda.
    nav_order = models.JSONField(default=list, blank=True)
    # Voci di navigazione nascoste dall'utente (stesse chiavi). Le sezioni restano
    # raggiungibili dal loro indirizzo: qui si decide solo cosa mostra il menu.
    nav_hidden = models.JSONField(default=list, blank=True)
    # Lingua dell'interfaccia e delle mail (settings.LANGUAGES).
    language = models.CharField(max_length=8, choices=settings.LANGUAGES, default="it")

    # Avvisi (letture della banca, budget): notifica sul telefono e mail. Con
    # ``notify_only_news`` una lettura senza niente di nuovo non avvisa.
    notify_push = models.BooleanField(default=True)
    notify_email = models.BooleanField(default=True)
    notify_only_news = models.BooleanField(default=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        ordering = ["email"]

    def __str__(self) -> str:
        return self.display_name or self.email

    def save(self, *args, **kwargs):
        self.email = normalize_email(self.email)
        if not self.display_name:
            self.display_name = self.email.split("@")[0]
        super().save(*args, **kwargs)

    @property
    def is_placeholder(self) -> bool:
        return self.email.endswith(f"@{PLACEHOLDER_DOMAIN}")

    @property
    def is_email_verified(self) -> bool:
        return self.email_verified_at is not None


class PushSubscription(models.Model):
    """Un telefono o un browser che riceve le notifiche push (ADR 0028).

    E' quello che il browser da' con ``pushManager.subscribe``: l'indirizzo del
    servizio push (Google, Apple, Mozilla) e le due chiavi per cifrare il
    messaggio. Uno per dispositivo; quando il servizio risponde che non esiste
    piu' (404/410) si cancella da solo.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions"
    )
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"push di {self.user_id}"
