from __future__ import annotations
from django.db import transaction
from django.utils import timezone
from .models import RenderJob, RenderEntitlement


def get_entitlement(user) -> RenderEntitlement:
    ent, _ = RenderEntitlement.objects.get_or_create(owner=user, defaults={'credits_remaining': 0})
    return ent


def refund_long_render_entitlement(job) -> bool:
    """Refund the credit consumed by ``job`` exactly once.

    Safe to call from both the cancel endpoint and the worker task: the row
    lock plus the ``entitlement_consumed`` flag make concurrent calls
    idempotent. Nothing is refunded once an output file exists.
    """
    with transaction.atomic():
        locked = RenderJob.objects.select_for_update().filter(id=job.id).first()
        if locked is None or not locked.entitlement_consumed or locked.output_storage_key:
            return False
        ent = RenderEntitlement.objects.select_for_update().get_or_create(
            owner=locked.owner,
            defaults={'credits_remaining': 0},
        )[0]
        ent.credits_remaining += 1
        ent.save(update_fields=['credits_remaining', 'updated_at'])
        locked.entitlement_consumed = False
        locked.save(update_fields=['entitlement_consumed', 'updated_at'])
        return True


def create_long_render_job(*, user, project, edl: dict, duration_seconds: float, resolution: str, aspect_ratio: str):
    """Create a server render job behind the PAID GATE.

    Long-video rendering is a PAID feature. No entitlement => block (no render starts).
    No payment gateway in v1; entitlements/credits are granted manually for now.
    """
    with transaction.atomic():
        ent = RenderEntitlement.objects.select_for_update().get_or_create(owner=user, defaults={'credits_remaining': 0})[0]
        if ent.credits_remaining <= 0:
            return {
                'ok': False,
                'code': 'paid_render_required',
                'error': 'Long-video rendering is a paid feature (it uses server compute). You have no render credits. Short exports (2 minutes or less) are free in the browser. Payment/credit top-up is not enabled in this build.',
            }

        job = RenderJob.objects.create(
            owner=user,
            project=project,
            state=RenderJob.STATE_QUEUED,
            progress_pct=0,
            eta_seconds=None,
            input_edl=edl or {},
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            duration_seconds=float(duration_seconds or 0),
            requires_entitlement=True,
            entitlement_consumed=False,
            metadata={'type': 'long_render'},
        )
        # Metering: consume one entitlement when the job is accepted (Phase 1 gate + Phase 2 enforcement).
        ent.credits_remaining -= 1
        ent.save(update_fields=['credits_remaining', 'updated_at'])
        job.entitlement_consumed = True
        job.save(update_fields=['entitlement_consumed'])

    # Enqueue after commit (import locally to avoid hard celery dependency at import time)
    try:
        from .tasks import run_render_job
        run_render_job.delay(str(job.id))
    except Exception:
        # Queue not running (e.g. local dev without Redis/Celery) — job stays queued with honest state.
        pass

    return {'ok': True, 'job': job}
