import os
import uuid
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

from fastapi import HTTPException, status
from config import config


class FileTransferManager:
    """
    Explicit shared-folder file manager with strict sandbox path validation,
    conflict/overwrite confirmation checks, atomic staging files (.part),
    transfer progress tracking, and safe cancellation/interruption cleanup.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.active_transfers: Dict[str, Dict[str, Any]] = {}

    def list_shared_folders(self) -> List[Dict[str, Any]]:
        folders = config.state.get("shared_folders", [])
        result = []
        for f in folders:
            p = Path(f["path"])
            result.append(
                {
                    "folder_id": f["folder_id"],
                    "alias": f["alias"],
                    "path": str(p),
                    "writable": bool(f.get("writable", True)),
                    "exists": p.exists() and p.is_dir(),
                }
            )
        return result

    def add_shared_folder(self, alias: str, folder_path: str, writable: bool = True) -> Dict[str, Any]:
        p = Path(folder_path).resolve()
        # Prevent sharing the root drive (e.g. C:\) directly
        if p.parent == p:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Sharing an entire root drive (e.g. C:\\) is prohibited for security. Please choose a specific folder.",
            )
        p.mkdir(parents=True, exist_ok=True)
        folder_id = "share_" + uuid.uuid4().hex[:8]
        entry = {
            "folder_id": folder_id,
            "alias": alias.strip() or p.name,
            "path": str(p),
            "writable": bool(writable),
        }
        folders = list(config.state.get("shared_folders", []))
        folders.append(entry)
        config.state["shared_folders"] = folders
        config.save_state()
        config.append_audit_log(
            event_type="FILE_SHARE",
            operation="ADD_SHARED_FOLDER",
            status="SUCCESS",
            details=f"Shared folder '{entry['alias']}' -> {entry['path']} (writable={writable})",
        )
        return entry

    def remove_shared_folder(self, folder_id: str) -> bool:
        folders = list(config.state.get("shared_folders", []))
        new_folders = [f for f in folders if f.get("folder_id") != folder_id]
        if len(new_folders) == len(folders):
            return False
        config.state["shared_folders"] = new_folders
        config.save_state()
        return True

    def _get_shared_folder(self, folder_id: str) -> Dict[str, Any]:
        for f in config.state.get("shared_folders", []):
            if f["folder_id"] == folder_id:
                return f
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Shared folder '{folder_id}' is not configured or not authorized.",
        )

    def resolve_safe_path(
        self, folder_id: str, rel_path: str = "", require_writable: bool = False
    ) -> Tuple[Path, Path, Dict[str, Any]]:
        """
        Resolve a relative path within an explicitly shared folder and strictly verify
        that it does not escape the shared folder root via '..' or symlinks.
        """
        folder = self._get_shared_folder(folder_id)
        if require_writable and not folder.get("writable", False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Shared folder '{folder['alias']}' is read-only.",
            )

        root = Path(folder["path"]).resolve()
        root.mkdir(parents=True, exist_ok=True)

        cleaned_rel = (rel_path or "").strip().lstrip("/\\")
        target = (root / cleaned_rel).resolve()

        # Verify target is inside root
        try:
            target.relative_to(root)
        except ValueError:
            config.append_audit_log(
                event_type="SECURITY_ALERT",
                operation="PATH_TRAVERSAL_BLOCKED",
                status="BLOCKED",
                details=f"Attempted path escape: folder={folder_id}, rel_path={rel_path}",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: Path traversal outside shared folder root is forbidden.",
            )

        return root, target, folder

    def browse_directory(self, folder_id: str, rel_path: str = "") -> Dict[str, Any]:
        root, target, folder = self.resolve_safe_path(folder_id, rel_path, require_writable=False)
        if not target.exists():
            raise HTTPException(status_code=404, detail="Directory does not exist.")
        if not target.is_dir():
            raise HTTPException(status_code=400, detail="Specified path is not a directory.")

        items: List[Dict[str, Any]] = []
        for entry in target.iterdir():
            # Hide temporary staging files from normal listing
            if entry.name.startswith(".part_"):
                continue
            try:
                st = entry.stat()
                rel = str(entry.relative_to(root)).replace("\\", "/")
                items.append(
                    {
                        "name": entry.name,
                        "rel_path": rel,
                        "is_dir": entry.is_dir(),
                        "size_bytes": 0 if entry.is_dir() else st.st_size,
                        "modified_at": datetime.fromtimestamp(
                            st.st_mtime, tz=timezone.utc
                        ).isoformat(),
                        "extension": "" if entry.is_dir() else entry.suffix.lower().lstrip("."),
                    }
                )
            except Exception:
                continue

        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
        current_rel = "" if target == root else str(target.relative_to(root)).replace("\\", "/")
        return {
            "folder_id": folder_id,
            "alias": folder["alias"],
            "writable": bool(folder.get("writable", True)),
            "current_rel_path": current_rel,
            "items": items,
        }

    def create_subdirectory(self, folder_id: str, rel_path: str, dir_name: str) -> Dict[str, Any]:
        safe_name = Path(dir_name.strip()).name
        if not safe_name or safe_name in (".", ".."):
            raise HTTPException(status_code=400, detail="Invalid folder name.")
        combined = f"{rel_path}/{safe_name}" if rel_path else safe_name
        root, target, _ = self.resolve_safe_path(folder_id, combined, require_writable=True)
        target.mkdir(parents=True, exist_ok=True)
        return {
            "success": True,
            "rel_path": str(target.relative_to(root)).replace("\\", "/"),
            "name": safe_name,
        }

    def check_upload_conflict(
        self, folder_id: str, rel_dir: str, filename: str
    ) -> Dict[str, Any]:
        safe_name = Path(filename).name
        combined = f"{rel_dir}/{safe_name}" if rel_dir else safe_name
        _, target, _ = self.resolve_safe_path(folder_id, combined, require_writable=True)
        if target.exists() and target.is_file():
            st = target.stat()
            return {
                "exists": True,
                "filename": safe_name,
                "existing_size_bytes": st.st_size,
                "existing_modified_at": datetime.fromtimestamp(
                    st.st_mtime, tz=timezone.utc
                ).isoformat(),
            }
        return {"exists": False, "filename": safe_name}

    BLOCKED_UPLOAD_EXTENSIONS = {
        ".scr",
        ".pif",
        ".com",
        ".hta",
        ".cpl",
        ".msc",
        ".lnk",
        ".url",
    }
    MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB per file limit

    def init_chunked_upload(
        self,
        folder_id: str,
        rel_dir: str,
        filename: str,
        total_bytes: int,
        overwrite: bool = False,
        device_name: str = "Mobile",
    ) -> Dict[str, Any]:
        """
        Initialize a tracked, cancellable, and interruption-safe upload session.
        Writes to a hidden staging file (.part_<transfer_id>) until finalized.
        """
        safe_name = Path(filename or "").name.strip()
        if not safe_name or safe_name in (".", ".."):
            raise HTTPException(status_code=400, detail="Invalid or empty filename.")

        invalid_chars = set('<>:"/\\|?*')
        if any(ch in invalid_chars or ord(ch) < 32 for ch in safe_name):
            raise HTTPException(
                status_code=400,
                detail="Filename contains invalid Windows filesystem characters.",
            )

        ext = Path(safe_name).suffix.lower()
        if ext in self.BLOCKED_UPLOAD_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unsupported file format '{ext}': Executable Windows shell shortcuts and "
                    "screensaver scripts are restricted for workstation security."
                ),
            )

        if int(total_bytes) < 0:
            raise HTTPException(status_code=400, detail="Invalid negative file size.")

        if int(total_bytes) > self.MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail="File exceeds the 2 GB maximum single-upload size limit.",
            )

        combined = f"{rel_dir}/{safe_name}" if rel_dir else safe_name
        root, target, _ = self.resolve_safe_path(folder_id, combined, require_writable=True)
        target.parent.mkdir(parents=True, exist_ok=True)

        if target.exists() and not overwrite:
            st = target.stat()
            return {
                "status": "CONFLICT_EXISTS",
                "requires_confirmation": True,
                "filename": safe_name,
                "existing_size_bytes": st.st_size,
                "message": f"File '{safe_name}' already exists. Confirm overwrite to replace it.",
            }

        transfer_id = "tx_" + uuid.uuid4().hex[:12]
        temp_path = target.parent / f".part_{transfer_id}_{safe_name}"
        # Create empty staging file
        temp_path.write_bytes(b"")

        record = {
            "transfer_id": transfer_id,
            "folder_id": folder_id,
            "filename": safe_name,
            "rel_path": str(target.relative_to(root)).replace("\\", "/"),
            "target_path": str(target),
            "temp_path": str(temp_path),
            "total_bytes": max(0, int(total_bytes)),
            "received_bytes": 0,
            "status": "IN_PROGRESS",
            "overwrite": bool(overwrite),
            "device_name": device_name,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self.active_transfers[transfer_id] = record
        return {
            "status": "READY",
            "transfer_id": transfer_id,
            "filename": safe_name,
            "total_bytes": record["total_bytes"],
        }

    def write_upload_chunk(self, transfer_id: str, chunk_bytes: bytes) -> Dict[str, Any]:
        with self._lock:
            tx = self.active_transfers.get(transfer_id)
            if not tx:
                raise HTTPException(status_code=404, detail="Transfer session not found.")
            if tx["status"] != "IN_PROGRESS":
                raise HTTPException(
                    status_code=400, detail=f"Transfer is currently {tx['status']}."
                )
            temp_path = Path(tx["temp_path"])
            with open(temp_path, "ab") as f:
                f.write(chunk_bytes)
            tx["received_bytes"] += len(chunk_bytes)
            pct = (
                round((tx["received_bytes"] / tx["total_bytes"]) * 100, 1)
                if tx["total_bytes"] > 0
                else 100.0
            )
            return {
                "transfer_id": transfer_id,
                "status": "IN_PROGRESS",
                "received_bytes": tx["received_bytes"],
                "total_bytes": tx["total_bytes"],
                "progress_percent": min(100.0, pct),
            }

    def finalize_upload(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            tx = self.active_transfers.get(transfer_id)
            if not tx:
                raise HTTPException(status_code=404, detail="Transfer session not found.")
            if tx["status"] != "IN_PROGRESS":
                raise HTTPException(
                    status_code=400, detail=f"Cannot finalize transfer with status {tx['status']}."
                )

            temp_path = Path(tx["temp_path"])
            target_path = Path(tx["target_path"])

            if not temp_path.exists():
                tx["status"] = "FAILED"
                raise HTTPException(status_code=500, detail="Staging file missing.")

            # Verify completeness if total_bytes was specified
            if tx["total_bytes"] > 0 and tx["received_bytes"] < tx["total_bytes"]:
                # Interrupted / incomplete upload! Clean up staging file safely.
                try:
                    temp_path.unlink(missing_ok=True)
                except Exception:
                    pass
                tx["status"] = "INTERRUPTED_CLEANED"
                config.append_audit_log(
                    event_type="FILE_TRANSFER",
                    operation="UPLOAD_INTERRUPTED",
                    status="CLEANED_UP",
                    device_name=tx["device_name"],
                    details=f"Incomplete upload for {tx['filename']} ({tx['received_bytes']}/{tx['total_bytes']} bytes); staging file removed safely.",
                )
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Upload interrupted before completion ({tx['received_bytes']}/{tx['total_bytes']} bytes). "
                        "Incomplete staging file was safely cleaned up without corrupting existing files."
                    ),
                )

            # Atomically move staging file into place
            os.replace(str(temp_path), str(target_path))
            tx["status"] = "COMPLETED"

            config.append_audit_log(
                event_type="FILE_TRANSFER",
                operation="UPLOAD_FILE",
                status="SUCCESS",
                device_name=tx["device_name"],
                details=f"Uploaded {tx['filename']} ({tx['received_bytes']} bytes)",
            )
            return {
                "status": "COMPLETED",
                "transfer_id": transfer_id,
                "filename": tx["filename"],
                "rel_path": tx["rel_path"],
                "size_bytes": tx["received_bytes"],
            }

    def cancel_upload(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            tx = self.active_transfers.get(transfer_id)
            if not tx:
                raise HTTPException(status_code=404, detail="Transfer session not found.")
            temp_path = Path(tx["temp_path"])
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except Exception:
                pass
            tx["status"] = "CANCELLED"
            config.append_audit_log(
                event_type="FILE_TRANSFER",
                operation="CANCEL_UPLOAD",
                status="CANCELLED",
                device_name=tx["device_name"],
                details=f"Cancelled upload of {tx['filename']} and cleaned staging file",
            )
            return {
                "status": "CANCELLED",
                "transfer_id": transfer_id,
                "filename": tx["filename"],
                "message": "Transfer cancelled and partial staging data removed safely.",
            }

    def get_transfer_status(self, transfer_id: str) -> Dict[str, Any]:
        with self._lock:
            tx = self.active_transfers.get(transfer_id)
            if not tx:
                raise HTTPException(status_code=404, detail="Transfer not found.")
            return dict(tx)


file_manager = FileTransferManager()
