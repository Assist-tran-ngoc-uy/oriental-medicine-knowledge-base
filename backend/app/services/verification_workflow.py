from app.models.entities import ReviewStatus

ALLOWED_TRANSITIONS: dict[ReviewStatus, set[ReviewStatus]] = {
    ReviewStatus.UNREVIEWED: {
        ReviewStatus.NEEDS_REVIEW,
        ReviewStatus.NEEDS_SECOND_REVIEW,
        ReviewStatus.UNCERTAIN,
        ReviewStatus.REJECTED,
        ReviewStatus.SUPERSEDED,
    },
    ReviewStatus.RAW: {ReviewStatus.VALIDATING, ReviewStatus.SUPERSEDED},
    ReviewStatus.VALIDATING: {
        ReviewStatus.NEEDS_RETRY,
        ReviewStatus.NEEDS_REVIEW,
        ReviewStatus.UNCERTAIN,
    },
    ReviewStatus.NEEDS_RETRY: {ReviewStatus.RAW, ReviewStatus.UNCERTAIN, ReviewStatus.SUPERSEDED},
    ReviewStatus.NEEDS_REVIEW: {
        ReviewStatus.NEEDS_SECOND_REVIEW,
        ReviewStatus.UNCERTAIN,
        ReviewStatus.REJECTED,
    },
    ReviewStatus.NEEDS_SECOND_REVIEW: {
        ReviewStatus.VERIFIED,
        ReviewStatus.UNCERTAIN,
        ReviewStatus.REJECTED,
    },
    ReviewStatus.UNCERTAIN: {
        ReviewStatus.NEEDS_REVIEW,
        ReviewStatus.REJECTED,
        ReviewStatus.SUPERSEDED,
    },
    ReviewStatus.VERIFIED: {ReviewStatus.NEEDS_REVIEW, ReviewStatus.SUPERSEDED},
    ReviewStatus.REJECTED: {ReviewStatus.RAW, ReviewStatus.SUPERSEDED},
    ReviewStatus.SUPERSEDED: set(),
}


class InvalidReviewTransition(ValueError):
    pass


def validate_transition(current: ReviewStatus, target: ReviewStatus) -> None:
    if target == current:
        return
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidReviewTransition(
            f"Không cho phép chuyển trực tiếp từ {current.value} sang {target.value}"
        )
