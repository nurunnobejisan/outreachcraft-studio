"""Unit tests for Italian reply sentiment classification fallback."""

from app.sentiment import build_interested_booking_reply, classify_sentiment_fallback


def test_classify_sentiment_all_five_labels():
    assert classify_sentiment_fallback("Sì, dimmi pure! Mandami il video") == "Interested"
    assert classify_sentiment_fallback("Quanto costa il servizio?") == "Question"
    assert classify_sentiment_fallback("Abbiamo già un'agenzia che ci segue") == "Objection"
    assert classify_sentiment_fallback("No grazie, non ci interessa") == "Not Interested"
    assert classify_sentiment_fallback("Stop, non scrivete più") == "Unsubscribe"


def test_build_interested_booking_reply():
    reply = build_interested_booking_reply("Trattoria Roma", "http://127.0.0.1:8000/b/7")
    assert "Trattoria Roma" in reply
    assert "http://127.0.0.1:8000/b/7" in reply
