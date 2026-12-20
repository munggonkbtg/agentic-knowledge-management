from regression.harness import NEW_SETUP, SETUP, kb_picture, queue_upload


def test_upload_and_rollback_round_trip(upload_env):  # type: ignore[no-untyped-def]
    svc, runner = upload_env
    before = kb_picture(svc)
    job_id = queue_upload(svc, {SETUP: (NEW_SETUP, "existing_knowledge_update")})
    svc.run(job_id)
    assert kb_picture(svc) != before
    svc.rollback(job_id)
    assert kb_picture(svc) == before
