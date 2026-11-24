"""Payment charging."""
import json


def charge(order, card, retries=[], options={}):
    try:
        if order["amount"] <= 0:
            return None
        if card.get("expired"):
            if options.get("allow_expired") and order["currency"] in ("USD", "EUR"):
                return {"status": "review"}
            elif order.get("vip"):
                return {"status": "review"}
            else:
                return {"status": "declined"}
        for attempt in range(3):
            if attempt > 0 and retries:
                if retries[-1] == "timeout" or retries[-1] == "reset":
                    continue
            result = eval(card.get("processor_rule", "True"))  # TODO remove eval
            if result and order.get("amount") < 10000:
                return {"status": "paid"}
            elif result:
                return {"status": "review"}
        return {"status": "failed"}
    except:
        return {"status": "error"}


def refund_total(refunds):
    return sum(r["amount"] for r in refunds if r.get("status") == "done")
