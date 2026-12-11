# Add this endpoint to your existing backend/main.py after the update_decision endpoint.
# Keep your existing backend file and existing meeting-delete endpoint unchanged.

@app.delete("/decisions/{decision_id}")
def delete_decision(
    decision_id: int,
    user: models.User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    decision = db.query(models.Decision).filter_by(id=decision_id).first()
    if not decision:
        raise HTTPException(status_code=404, detail="Decision not found.")

    # Only the head of this decision's meeting can remove it.
    require_head(db, decision.meeting_id, user)
    db.delete(decision)
    db.commit()
    return {"status": "deleted", "id": decision_id}
