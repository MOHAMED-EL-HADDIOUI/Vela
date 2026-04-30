from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from vela import dependencies as deps

router = APIRouter()

@router.get("/eval/results")
async def eval_results(tenant=Depends(deps.get_current_tenant if hasattr(deps, "get_current_tenant") else None)):
    from vela.eval import VelaEvaluator
    evaluator = VelaEvaluator()
    history = evaluator.load_history(limit=10)
    return {"runs": history}

@router.get("/dashboard", response_class=HTMLResponse)
async def eval_dashboard(request: Request):
    from vela.eval import VelaEvaluator
    evaluator = VelaEvaluator()
    history = evaluator.load_history(limit=10)
    from vela.api import templates
    return templates.TemplateResponse(
        "dashboard.html", {"request": request, "runs": history}
    )
