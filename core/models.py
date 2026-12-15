from django.db import models


class Novedad(models.Model):
    """Aviso institucional mostrado en el home (staff / portal paciente)."""

    class Audiencia(models.TextChoices):
        ALL = 'all', 'Todos'
        STAFF = 'staff', 'Personal'
        PACIENTE = 'paciente', 'Paciente'

    titulo = models.CharField(max_length=200)
    cuerpo = models.TextField()
    fecha = models.DateField(
        null=True,
        blank=True,
        help_text='Fecha informativa mostrada en el banner (no controla vigencia).',
    )
    activo = models.BooleanField(default=True)
    audiencia = models.CharField(
        max_length=20,
        choices=Audiencia.choices,
        default=Audiencia.ALL,
    )
    orden = models.PositiveIntegerField(
        default=0,
        help_text='Menor = aparece antes.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['orden', '-fecha', '-id']
        verbose_name = 'novedad'
        verbose_name_plural = 'novedades'

    def __str__(self) -> str:
        return self.titulo
