from fastapi import HTTPException
from .models import FileSave


def register(app, token):
    def file_operation(attempt_id, name, args):
        try:
            response = app.state.manager.file(attempt_id, name, args)
        except KeyError:
            raise HTTPException(status_code=404, detail="Attempt not found.") from None
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from None
        if response["status"] == "conflict":
            raise HTTPException(status_code=409, detail=response["result"])
        if response["status"] != "completed":
            raise HTTPException(status_code=400, detail=response["result"])
        return response["result"]

    @app.get("/attempts/{attempt_id}/files")
    def list_files(attempt_id: str, path: str = "."):
        return {"entries": file_operation(attempt_id, "list_files", {"path": path})}

    @app.get("/attempts/{attempt_id}/file")
    def read_file(attempt_id: str, path: str):
        return file_operation(attempt_id, "read_editor_file", {"path": path})

    @app.put("/attempts/{attempt_id}/file")
    def save_file(attempt_id: str, request: FileSave):
        if len(request.content.encode("utf-8")) > 1024 * 1024:
            raise HTTPException(status_code=413, detail="File is too large.")
        return file_operation(attempt_id, "write_editor_file", request.model_dump())
