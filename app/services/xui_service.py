import asyncio
import logging
from datetime import datetime, timezone

import httpx

from app.core.security import decrypt_text
from app.database.models import Server, Plan
from app.xui.client import XUIClient, XuiClientPayload, SanaeiNodeApplyUnconfirmed

logger = logging.getLogger(__name__)
_PLAN_HWID_SYNC_TASKS: set[asyncio.Task] = set()

def schedule_plan_hwid_limit_sync(plan_id: int) -> None:
    """Start non-blocking propagation of a changed plan HWID limit.

    Keeping this out of the Telegram/web request path makes plan editing return
    immediately while the v3.8.0 bulk API updates existing subscribers.
    """
    try:
        task = asyncio.create_task(XuiService().sync_plan_hwid_limit(int(plan_id)))
    except RuntimeError:
        # No running loop only occurs in import/migration contexts; there are no
        # active subscribers to synchronize there.
        return
    _PLAN_HWID_SYNC_TASKS.add(task)

    def _finished(done: asyncio.Task) -> None:
        _PLAN_HWID_SYNC_TASKS.discard(done)
        if done.cancelled():
            return
        try:
            result = done.result()
            errors = list((result or {}).get('errors') or [])
            if errors:
                logger.warning('Plan HWID sync completed with errors: plan_id=%s errors=%s', plan_id, errors)
        except Exception:
            logger.exception('Plan HWID sync failed: plan_id=%s', plan_id)

    task.add_done_callback(_finished)


class XuiService:
    @staticmethod
    def happ_link_enabled(server: Server | None, plan: Plan | None = None) -> bool:
        """Happ delivery is opt-in on an X-UI *retail plan*, not on the server.

        Old server-level flags are intentionally ignored so reseller, trial and
        conversion accounts can never inherit a server-wide Happ policy.
        """
        return bool(
            server is not None and server.server_type == 'xui'
            and plan is not None and plan.server_id == server.id
            and str((plan.meta or {}).get('happ_encrypted_sub', '')).strip().lower() in {'true','1','yes','on'}
        )

    @classmethod
    async def service_happ_enabled(cls, db, server: Server | None, service, plan: Plan | None = None) -> bool:
        """The selected retail plan controls delivery, independent of order history."""
        if service is None or service.reseller_id is not None or not service.plan_id:
            return False
        from sqlalchemy import select
        from app.database.models import ServiceConversion
        if plan is None and service.plan_id:
            plan = await db.get(Plan, service.plan_id)
        if not cls.happ_link_enabled(server, plan):
            return False
        # Conversions use ordinary subscriptions even when the destination
        # plan happens to be sold with Happ to direct purchasers.
        converted = (await db.execute(select(ServiceConversion.id).where(
            ServiceConversion.target_service_id == service.id
        ).limit(1))).scalar_one_or_none()
        if converted is not None:
            return False
        # Imported services and admin-created retail purchases may not have a
        # linked paid Order. Never silently bypass an explicit plan policy.
        return True

    async def _happ_in_current_session(self, xui: XUIClient, server: Server, email: str) -> str | None:
        try:
            return await xui.get_happ_encrypted_link(email)
        except Exception as exc:
            logger.warning('Happ generation unavailable on server_id=%s: %s', server.id, exc)
            return None

    async def delivery_subscription_link(self, server: Server, email: str, normal_link: str | None = None, *, plan: Plan | None = None) -> str | None:
        """Respect per-plan delivery mode; never downgrade Happ to raw subscription.

        A failed/not-yet-enabled Happ endpoint returns None, so the bot can
        explain the issue without disclosing the normal subscription URL.
        """
        if not self.happ_link_enabled(server, plan):
            return normal_link
        client = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await client.login():
                raise RuntimeError('Sanaei login failed for Happ link generation')
            return await client.get_happ_encrypted_link(email)
        except Exception as exc:
            logger.warning('Happ link generation failed for server_id=%s client=%s: %s', server.id, email, exc)
            return None
        finally:
            await client.close()

    async def resolve_service_subscription(self, db, server, service, plan=None, *, refresh_happ=False):
        """Resolve the same exact link for Telegram captions, QR and Mini App copy."""
        if server is not None and str(server.server_type or '').lower() in {'pasarguard','nx', 'rebecca'}:
            from app.services.pasarguard_service import PasarGuardService
            # Repair previously stored links from the authoritative panel read.
            link = await PasarGuardService().current_subscription_link(
                server, service.xui_email or service.client_username,
                {'subscription_url': service.sub_link},
            )
            service.sub_link = link or None
            return link or None
        if plan is None and service.plan_id:
            plan = await db.get(Plan, service.plan_id)
        link = str(service.sub_link or '').strip()
        if await self.service_happ_enabled(db, server, service, plan):
            if refresh_happ or not link.startswith('happ://crypt5/'):
                link = await self.delivery_subscription_link(server, service.xui_email or service.client_username, plan=plan)
            if not isinstance(link, str) or not link.startswith('happ://crypt5/') or not link.removeprefix('happ://crypt5/'):
                service.sub_link = None
                return None
        elif link.startswith('happ://'):
            link = await self.normal_subscription_link(server, service.xui_email or service.client_username)
        service.sub_link = link or None
        return link or None

    async def normal_subscription_link(self, server: Server, email: str) -> str | None:
        """Rehydrate an ordinary subscription when a legacy stored link is Happ."""
        client = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await client.login():
                return None
            found = await client.find_client(email)
            if not found:
                return None
            info = found.get('client') or {}
            traffic = found.get('traffic') or {}
            sub_id = (info.get('subId') or info.get('sub_id')
                      or traffic.get('subId') or traffic.get('sub_id'))
            return self.build_subscription_link(server, sub_id, email)
        except Exception as exc:
            logger.warning('Normal subscription recovery unavailable on server_id=%s: %s', server.id, exc)
            return None
        finally:
            await client.close()

    def _safe_text(self, value):
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _safe_uuid(self, *values):
        for value in values:
            text = self._safe_text(value)
            if text and not text.isdigit():
                return text
        return None

    async def test_server(self, server: Server) -> tuple[bool, list[dict]]:
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            ok = await xui.login()
            if not ok: return False, []
            return True, await xui.get_inbounds()
        finally: await xui.close()


    @staticmethod
    def unavailable_pending_deletes():
        return {
            "state": "unavailable", "checked_at": datetime.now(timezone.utc).isoformat(),
            "node_count": None, "checked_nodes": 0, "pending_count": None,
            "quarantined_count": None, "nodes": [],
        }

    async def pending_delete_diagnostics(self, server: Server) -> dict:
        """Bounded, safe aggregate of directly enrolled nodes, for administrators.

        Counts are advisory (master's local pending-delete queue), not evidence
        of runtime convergence. Never use them for automatic deletion or billing.
        """
        result = self.unavailable_pending_deletes()
        xui = None
        try:
            async with asyncio.timeout(12):
                xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
                if not await xui.login():
                    return result
                ids = await xui.direct_node_ids()
                result["node_count"] = len(ids)
                # A hostile/misconfigured panel cannot create unbounded work.
                gate = asyncio.Semaphore(4)
                async def read(node_id):
                    row = {"node_id": node_id, "state": "unavailable",
                           "pending_count": None, "quarantined_count": None}
                    async with gate:
                        try:
                            async with asyncio.timeout(4):
                                counts = await xui.read_pending_delete_summary(node_id)
                            row.update(counts, state="complete")
                        except Exception:
                            pass
                    result["nodes"].append(row)
                await asyncio.gather(*(read(n) for n in ids[:32]))
        except Exception:
            # Unsupported old versions, malformed responses, timeout/forbidden:
            # explicitly unavailable or partial, never inferred zero counts.
            pass
        finally:
            if xui is not None:
                await xui.close()
        verified = [row for row in result["nodes"] if row["state"] == "complete"]
        result["nodes"].sort(key=lambda row: row["node_id"])
        result["checked_nodes"] = len(verified)
        if result["node_count"] == len(verified):
            result.update(state="complete", pending_count=sum(row["pending_count"] for row in verified),
                          quarantined_count=sum(row["quarantined_count"] for row in verified))
        elif verified:
            result["state"] = "partial"
        result["checked_at"] = datetime.now(timezone.utc).isoformat()
        return result

    def _identifier_tokens(self, values):
        result = []
        for value in values or []:
            text = self._safe_text(value)
            if not text:
                continue
            if text not in result:
                result.append(text)
            if text.startswith('http://') or text.startswith('https://'):
                token = text.rstrip('/').split('/')[-1].strip()
                if token and token not in result:
                    result.append(token)
        return result

    def build_subscription_link(self, server: Server, sub_id: str | None, fallback_email: str | None = None) -> str | None:
        if not sub_id and not fallback_email:
            return None
        base = (getattr(server, 'subscription_url', None) or '').strip() or server.panel_url.rstrip('/') + '/sub/'
        base = base.strip()
        token = sub_id or fallback_email
        if '{sub_id}' in base:
            return base.replace('{sub_id}', token)
        if '{token}' in base:
            return base.replace('{token}', token)
        if base.endswith('/'):
            return base + token
        return base + '/' + token

    async def live_inbound_ids(self, server: Server) -> list[int]:
        if server.server_type != 'xui':
            return []
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            rows = await xui.get_inbounds()
            ids: list[int] = []
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                try:
                    iid = int(row.get('id'))
                except Exception:
                    continue
                if iid > 0 and iid not in ids:
                    ids.append(iid)
            return ids
        finally:
            await xui.close()

    async def list_client_snapshots(self, server: Server, *, strict: bool = False) -> list[dict]:
        """List panel clients once and normalize them for admin reconciliation.

        The manual expired-list repair can inspect hundreds of inactive DB rows.
        One list call per server is dramatically safer than logging in once per
        service, while unresolved legacy identifiers can still fall back to the
        targeted lookup path.
        """
        if str(getattr(server, 'server_type', '') or '').lower() != 'xui':
            return []
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            if strict:
                data = await xui._client_api_request("GET", "/panel/api/clients/list")
                if not isinstance(data, dict) or data.get("success") is not True:
                    raise RuntimeError("Sanaei bulk client list unavailable")
                obj = data.get("obj")
            else:
                obj = await xui.list_clients()
            candidates = obj
            if isinstance(obj, dict):
                for key in ('items', 'list', 'rows', 'clients', 'data'):
                    if isinstance(obj.get(key), list):
                        candidates = obj.get(key)
                        break
            if strict:
                if not isinstance(candidates, list) or len(candidates) > 20000:
                    raise ValueError("Invalid Sanaei bulk client list")
                if isinstance(obj, dict):
                    totals = [obj[k] for k in ("total", "totalCount", "totalRecords") if k in obj]
                    if any(type(n) is not int or n != len(candidates) for n in totals):
                        raise ValueError("Incomplete Sanaei bulk client list")
            seen = set()
            result: list[dict] = []
            for row in candidates if isinstance(candidates, list) else []:
                if not isinstance(row, dict):
                    if strict: raise ValueError("Invalid Sanaei bulk user row")
                    continue
                client = dict(row.get('client') or row)
                email = self._safe_text(client.get('email') or row.get('email'))
                if not email or (strict and (client.get('email') != email or email.casefold() in seen)):
                    if strict: raise ValueError("Invalid or duplicate Sanaei bulk user identity")
                    continue
                seen.add(email.casefold())
                inbound_ids: list[int] = []
                for raw in row.get('inboundIds') or row.get('inbound_ids') or client.get('inboundIds') or []:
                    try:
                        iid = int(raw)
                    except Exception:
                        continue
                    if iid > 0 and iid not in inbound_ids:
                        inbound_ids.append(iid)
                from app.services.usage_counters import first_counter
                used = first_counter((row,'usedTraffic'), (row,'used_traffic'), (client,'usedTraffic'), (client,'used_traffic'))
                total = first_counter((client,'totalGB'), (row,'totalGB'), (client,'total'))
                traffic = {}
                if used is not None: traffic.update(up=0, down=used)
                if total is not None: traffic['total'] = total
                result.append({'client':client, 'traffic':traffic, 'used_traffic':used,
                    'usage_known':used is not None, 'total_known':total is not None,
                    'inbound_ids':inbound_ids})
            return result
        finally:
            await xui.close()

    async def live_client_groups(self, server: Server) -> list[dict]:
        """Read current Sanaei client groups for the selected X-UI server.

        Groups are intentionally resolved live for the Plans screen so a group
        created directly in Sanaei can be selected without restarting D Bot.
        """
        if str(getattr(server, 'server_type', '') or '').lower() != 'xui':
            return []
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            rows = await xui.list_client_groups()
            result: list[dict] = []
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                name = str(row.get('name') or '').strip()
                if not name or any(item.get('name') == name for item in result):
                    continue
                count = row.get('clientCount', row.get('client_count', row.get('count')))
                try:
                    count = int(count) if count is not None else None
                except Exception:
                    count = None
                result.append({'name': name, 'client_count': count})
            return result
        finally:
            await xui.close()

    async def apply_reseller_group(self,server,email,group_name):
        xui=XUIClient(server.panel_url,server.username,decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():raise RuntimeError('X-UI login failed')
            await self._apply_plan_group(xui,email,group_name,clear_if_empty=True)
        finally:await xui.close()

    def _plan_group_name(self, plan: Plan | object | None) -> str:
        meta = getattr(plan, 'meta', None) or {}
        return str(meta.get('group_name') or '').strip()

    async def _apply_plan_group(
        self,
        xui: XUIClient,
        email: str,
        group_name: str | None,
        *,
        clear_if_empty: bool = False,
    ) -> None:
        group = str(group_name or '').strip()
        panel_email = str(email or '').strip()
        if not panel_email:
            return
        if not group and not clear_if_empty:
            return

        last_error: BaseException | None = None
        for attempt in range(2):
            try:
                if group:
                    await xui.bulk_add_clients_to_group([panel_email], group)
                else:
                    await xui.bulk_remove_clients_from_group([panel_email])
                return
            except Exception as exc:
                last_error = exc
                # A write can time out after Sanaei commits it. Verify the live
                # client before replaying the mutation to avoid blind retries.
                if self._is_transient_panel_error(exc):
                    try:
                        found = await xui.find_client(panel_email)
                    except Exception:
                        found = None
                    client = (found or {}).get('client') or {}
                    current_group = str(
                        client.get('groupName') or client.get('group_name') or client.get('group') or ''
                    ).strip()
                    if (group and current_group == group) or (not group and not current_group):
                        return
                    if attempt == 0:
                        await asyncio.sleep(0.35)
                        continue
                raise
        if last_error:
            raise last_error


    def _plan_inbound_mode(self, plan: Plan) -> str:
        return 'manual' if str((getattr(plan, 'meta', None) or {}).get('inbound_mode') or '').strip().lower() == 'manual' else 'automatic'

    def _plan_hwid_limit(self, plan: Plan | object | None) -> int:
        """Return the Sanaei registered-device cap saved on a public plan.

        3x-ui v3.8.0 defines limitHwid=0 as unlimited. The getattr fallback
        keeps referral/test pseudo-plan objects created by older D BOT builds
        compatible without forcing HWID on those services.
        """
        try:
            return max(int(getattr(plan, 'hwid_limit', 0) or 0), 0)
        except Exception:
            return 0

    def _configured_inbound_ids(self, server: Server, plan: Plan) -> list[int]:
        mode = self._plan_inbound_mode(plan)
        if mode == 'manual':
            raw_ids = list(plan.inbound_ids or [])
        else:
            meta = getattr(server, 'meta', None) or {}
            inbound_rows = meta.get('inbounds') or []
            # Automatic plans follow every currently enabled inbound. Keep the
            # legacy inbound_ids fallback for servers synced by older versions.
            raw_ids = [
                row.get('id')
                for row in inbound_rows
                if isinstance(row, dict) and row.get('enable') is not False
            ] or meta.get('inbound_ids') or plan.inbound_ids or []
        result: list[int] = []
        for item in raw_ids:
            try:
                iid = int(item.get('id') if isinstance(item, dict) else item)
            except Exception:
                continue
            if iid > 0 and iid not in result:
                result.append(iid)
        return result

    def _extract_live_inbound_ids(self, rows) -> list[int]:
        result: list[int] = []
        for row in rows or []:
            if not isinstance(row, dict) or row.get('enable', row.get('enabled', True)) is False:
                continue
            try:
                iid = int(row.get('id'))
            except Exception:
                continue
            if iid > 0 and iid not in result:
                result.append(iid)
        return result

    def server_inbound_mode(self, server: Server) -> str:
        """Return the server-level inbound scope used by reseller services.

        Reseller servers historically meant "all panel inbounds", so missing
        metadata remains automatic for backward compatibility. A future/manual
        reseller configuration can opt into a fixed selected list by storing
        ``meta['inbound_mode'] = 'manual'``.
        """
        meta = getattr(server, 'meta', None) or {}
        return 'manual' if str(meta.get('inbound_mode') or '').strip().lower() == 'manual' else 'automatic'

    async def _renewal_inbound_ids(
        self,
        xui: XUIClient,
        server: Server,
        *,
        mode: str,
        configured_ids: list[int] | None = None,
    ) -> list[int]:
        """Resolve the memberships that must be reasserted after renewal."""
        if mode == 'manual':
            ids: list[int] = []
            for item in configured_ids or []:
                try:
                    iid = int(item)
                except Exception:
                    continue
                if iid > 0 and iid not in ids:
                    ids.append(iid)
        else:
            # Read the panel at renewal time. Cached server metadata can be stale
            # after an inbound was added, and automatic scope means every active
            # inbound must be attached again after Sanaei re-enables the client.
            ids = self._extract_live_inbound_ids(await xui.get_inbounds())
        if not ids:
            scope = 'manual selection' if mode == 'manual' else 'automatic live list'
            raise RuntimeError(f'No active X-UI inbound is available for renewal ({scope})')
        return ids

    async def create_client_on_plan(self, server: Server, plan: Plan, email: str):
        payload = XuiClientPayload(
            email=email,
            total_gb=plan.volume_gb,
            expire_days=plan.duration_days,
            limit_hwid=self._plan_hwid_limit(plan),
        )
        return await self.create_client_on_inbounds(
            server,
            self._configured_inbound_ids(server, plan),
            payload,
            automatic=(self._plan_inbound_mode(plan) == 'automatic'),
            group_name=self._plan_group_name(plan),
        )

    async def create_client_on_inbounds(
        self,
        server: Server,
        inbound_ids: list[int],
        payload: XuiClientPayload,
        *,
        automatic: bool = True,
        group_name: str | None = None,
    ):
        """Create a client with one authenticated 3x-ui session.

        The normal purchase path uses only the official Client API:
        login -> clients/add -> clients/get. Inbounds are listed only when no
        IDs are configured or the panel rejects stale IDs, and the same HTTP
        session is reused for the retry.
        """
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed: ' + (xui.last_error or 'authentication failed'))

            # Check a selected group BEFORE creating the remote client. If the
            # administrator deleted the group in Sanaei after editing the
            # reseller/plan, fail early instead of leaving an untracked client
            # when the group attach would otherwise fail after provisioning.
            selected_group = str(group_name or '').strip()
            if selected_group:
                live_groups = await xui.list_client_groups()
                if selected_group not in {str(row.get('name') or '').strip() for row in live_groups}:
                    raise RuntimeError(
                        f'Selected Sanaei client group {selected_group!r} no longer exists on this server. '
                        'Update the group in Plans or Edit Reseller before creating another client.'
                    )

            clean_ids: list[int] = []
            for item in inbound_ids or []:
                try:
                    iid = int(item)
                except Exception:
                    continue
                if iid > 0 and iid not in clean_ids:
                    clean_ids.append(iid)

            # Automatic plans may recover their live inbound list when no
            # cached IDs exist. Manual plans must never silently fall back to
            # every server inbound because that would violate the saved scope.
            if not clean_ids and automatic:
                clean_ids = self._extract_live_inbound_ids(await xui.get_inbounds())
            if not clean_ids:
                raise RuntimeError('No active 3x-ui inbound is configured for this plan')

            try:
                created = await xui.add_client_to_inbounds(clean_ids, payload)
            except SanaeiNodeApplyUnconfirmed:
                raise
            except Exception as exc:
                # A panel may have had inbounds deleted/recreated manually. Refresh
                # once with the same session, then retry only for an ID-related error.
                message = str(exc).lower()
                duplicate_client_error = any(token in message for token in (
                    'email already in use', 'email is already in use',
                    'email already exists', 'duplicate email',
                    'username already in use', 'username already exists',
                ))
                inbound_error = (
                    not duplicate_client_error
                    and any(token in message for token in (
                        'inbound', 'record not found', 'not found', 'something went wrong',
                    ))
                )
                if not inbound_error or not automatic:
                    raise
                live_ids = self._extract_live_inbound_ids(await xui.get_inbounds())
                if not live_ids or live_ids == clean_ids:
                    raise
                clean_ids = live_ids
                created = await xui.add_client_to_inbounds(clean_ids, payload)

            results = []
            if isinstance(created, dict) and isinstance(created.get('results'), list):
                results.extend(created.get('results') or [])
            else:
                results.append(created)

            # The create payload already contains usable UUID/subId. Read back at
            # most twice to store any normalization performed by the panel.
            create_client = {}
            if isinstance(created, dict) and isinstance(created.get('_client'), dict):
                create_client = created['_client']
            sub_id = self._safe_text(create_client.get('subId'))
            uuid_val = self._safe_uuid(
                create_client.get('uuid'), create_client.get('id'),
                create_client.get('password'), create_client.get('auth'),
            )

            found = await xui.find_client(payload.email)
            if not found:
                await asyncio.sleep(0.25)
                found = await xui.find_client(payload.email)
            panel_email = payload.email
            if found:
                client = found.get('client') or {}
                panel_email = self._safe_text(client.get('email')) or panel_email
                sub_id = self._safe_text(client.get('subId') or client.get('sub_id')) or sub_id
                uuid_val = self._safe_uuid(
                    client.get('uuid'), client.get('id'), client.get('password'), client.get('auth'),
                ) or uuid_val

            # A plan may optionally map every created client to a Sanaei client
            # group. Group membership is separate from inbound membership and is
            # applied only after the client exists on the panel.
            try:
                await self._apply_plan_group(xui, panel_email, selected_group)
            except SanaeiNodeApplyUnconfirmed:
                # The master may already have applied the group; do not delete the client.
                raise
            except Exception:
                # The newly created client is not yet recorded in D Bot's DB.
                # Undo only THIS successful creation if its required group
                # assignment fails, preventing a quota rollback from leaving
                # an untracked client behind on the panel.
                try:
                    await xui.delete_client_by_email(panel_email)
                except SanaeiNodeApplyUnconfirmed:
                    raise
                except Exception:
                    logger.exception('Could not roll back new client after group assignment failed: %s', panel_email)
                raise

            return {
                'results': results,
                'sub_id': self._safe_text(sub_id),
                'uuid': self._safe_uuid(uuid_val),
                # Client creation is shared by public sales, trials, resellers,
                # and conversions. Happ is chosen *only* at retail delivery.
                'sub_link': self.build_subscription_link(server, sub_id, payload.email),
                'inbound_ids': clean_ids,
            }
        finally:
            await xui.close()

    async def query_client(self, server: Server, email: str):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.get_client_traffic(email)
        finally: await xui.close()

    async def client_username_exists(self, server: Server, username: str) -> bool:
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            return await xui.email_exists_casefold(username)
        finally:
            await xui.close()

    async def find_client_any(self, server: Server, keyword: str, *, exhaustive: bool = False):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.find_client(keyword, exhaustive=exhaustive)
        finally: await xui.close()

    async def find_client_by_identifiers(self, server: Server, *identifiers: str | None):
        """Find a client using every stable identifier we may have stored locally.

        Older reseller services can have a stale xui_email while the real panel
        client is still discoverable by client_username, UUID, Subscription ID or
        subscription link token.  This resolver keeps renew/revoke/delete flows
        from failing just because one local identifier is stale.
        """
        tokens = self._identifier_tokens(identifiers)
        if not tokens:
            return None
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            return await xui.find_client_by_identifiers(tokens)
        finally:
            await xui.close()

    def _is_transient_panel_error(self, exc: BaseException | None) -> bool:
        """Return True for a transport failure that is safe to reconcile.

        Renewal code may wrap the original httpx exception in RuntimeError after
        checking reset/update/attach state. Walk the exception chain as well as
        the message so reseller renewal never leaks a raw ReadTimeout to users.
        """
        current = exc
        seen: set[int] = set()
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            if isinstance(current, SanaeiNodeApplyUnconfirmed):
                return False
            if isinstance(current, httpx.TransportError):
                return True
            message = f'{type(current).__name__}: {current}'.lower()
            if any(token in message for token in (
                'readtimeout', 'connecttimeout', 'writetimeout', 'pooltimeout',
                'remoteprotocolerror', 'connection reset', 'connection aborted',
            )):
                return True
            current = current.__cause__ or current.__context__
        return False

    async def _reconcile_reseller_renew_after_timeout(
        self,
        server: Server,
        identifiers: list[str | None] | tuple[str | None, ...],
        total_gb: float,
        expire_days: int,
        *,
        inbound_mode: str = 'automatic',
        inbound_ids: list[int] | None = None,
    ):
        """Confirm a reseller renewal after an ambiguous panel timeout.

        Sanaei can commit a POST and then fail to return its response. A blind
        retry would reset traffic a second time. Instead open a fresh session,
        verify absolute quota/expiry/enable state, reassert every active inbound,
        and only report success when the desired state is visible on the panel.
        """
        tokens = self._identifier_tokens(identifiers)
        if not tokens:
            return None
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                return None
            found = await xui.find_client_by_identifiers(tokens)
            if not found or not found.get('client'):
                return None
            client = found.get('client') or {}
            panel_email = self._safe_text(client.get('email')) or tokens[0]

            try:
                target_total = int(float(total_gb or 0) * (1024 ** 3))
            except Exception:
                target_total = 0
            try:
                real_total = int(client.get('totalGB') or 0)
            except Exception:
                real_total = 0
            try:
                real_expiry = int(client.get('expiryTime') or 0)
            except Exception:
                real_expiry = 0

            enabled_raw = client.get('enable')
            enabled = enabled_raw is True or str(enabled_raw or '').strip().lower() in {
                '1', 'true', 'yes', 'on', 'enabled'
            }
            days = max(int(expire_days or 0), 0)
            now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
            expected_expiry = now_ms + days * 24 * 60 * 60 * 1000 if days > 0 else 0
            # The first request may have spent time waiting for Sanaei before the
            # timeout was raised. Fifteen minutes is intentionally generous while
            # still preventing an old expiry date from being mistaken as renewed.
            expiry_ok = (
                (expected_expiry == 0 and real_expiry == 0)
                or (expected_expiry > 0 and abs(real_expiry - expected_expiry) <= 15 * 60 * 1000)
            )
            total_ok = (target_total == 0 and real_total == 0) or real_total == target_total
            if not (enabled and total_ok and expiry_ok):
                return None

            mode = 'manual' if str(inbound_mode or '').strip().lower() == 'manual' else 'automatic'
            try:
                required_ids = await self._renewal_inbound_ids(
                    xui, server, mode=mode, configured_ids=inbound_ids or []
                )
            except Exception:
                return None
            if not required_ids:
                return None

            panel_ids = []
            for item in found.get('inbound_ids') or []:
                try:
                    iid = int(item)
                except Exception:
                    continue
                if iid > 0 and iid not in panel_ids:
                    panel_ids.append(iid)

            # Reassert the reseller-required inbound scope even when the read looks
            # correct. This repairs Sanaei auto-detach races for both modes.
            # Do not blindly repeat this POST on timeout: Sanaei may have committed
            # it already. Verification below decides whether another write is needed.
            attach_returned = True
            try:
                await xui.attach_client(panel_email, required_ids)
            except SanaeiNodeApplyUnconfirmed:
                raise
            except Exception as attach_exc:
                attach_returned = False
                if not self._is_transient_panel_error(attach_exc):
                    return None

            # A timed-out attach may still be committed, so verify with fresh
            # reads. Panels that omit inboundIds after a successful attach are
            # accepted only when the attach call itself returned successfully.
            latest = None
            membership_verified = False
            latest_ids: list[int] = []
            for delay in (0.0, 0.35, 0.8):
                if delay:
                    await asyncio.sleep(delay)
                latest = await xui.find_client(panel_email)
                latest_ids = []
                for item in (latest or {}).get('inbound_ids') or []:
                    try:
                        iid = int(item)
                    except Exception:
                        continue
                    if iid > 0 and iid not in latest_ids:
                        latest_ids.append(iid)
                if latest_ids and set(required_ids).issubset(set(latest_ids)):
                    panel_ids = latest_ids
                    membership_verified = True
                    break
                if not latest_ids and attach_returned:
                    # Some older panel builds omit inboundIds from client/get. A
                    # successful attach response is the best available proof.
                    panel_ids = required_ids
                    membership_verified = True
                    break

            if not membership_verified:
                missing_ids = [iid for iid in required_ids if iid not in latest_ids]
                try:
                    await xui.bulk_attach_clients([panel_email], missing_ids or required_ids)
                    panel_ids = required_ids
                    membership_verified = True
                except SanaeiNodeApplyUnconfirmed:
                    raise
                except Exception as bulk_exc:
                    if not self._is_transient_panel_error(bulk_exc):
                        return None
                    # bulkAttach can time out after commit as well. One final read
                    # is enough; never loop mutating calls indefinitely.
                    await asyncio.sleep(0.4)
                    latest = await xui.find_client(panel_email)
                    verified_ids = []
                    for item in (latest or {}).get('inbound_ids') or []:
                        try:
                            iid = int(item)
                        except Exception:
                            continue
                        if iid > 0 and iid not in verified_ids:
                            verified_ids.append(iid)
                    if verified_ids and set(required_ids).issubset(set(verified_ids)):
                        panel_ids = verified_ids
                        membership_verified = True

            if not membership_verified:
                return None
            if panel_ids and not set(required_ids).issubset(set(panel_ids)):
                return None

            if mode == 'manual' and panel_ids:
                extra_ids = [iid for iid in panel_ids if iid not in required_ids]
                if extra_ids:
                    detach_returned = False
                    try:
                        await xui.detach_client(panel_email, extra_ids)
                        detach_returned = True
                    except SanaeiNodeApplyUnconfirmed:
                        raise
                    except Exception as detach_exc:
                        if not self._is_transient_panel_error(detach_exc):
                            return None
                    latest_scope = None
                    for delay in (0.0, 0.35, 0.8):
                        if delay:
                            await asyncio.sleep(delay)
                        latest_scope = await xui.find_client(panel_email)
                        ids_now = []
                        for item in (latest_scope or {}).get('inbound_ids') or []:
                            try:
                                iid = int(item)
                            except Exception:
                                continue
                            if iid > 0 and iid not in ids_now:
                                ids_now.append(iid)
                        if ids_now:
                            if set(ids_now) == set(required_ids):
                                panel_ids = ids_now
                                latest = latest_scope or latest
                                break
                        elif detach_returned:
                            panel_ids = list(required_ids)
                            latest = latest_scope or latest
                            break
                    if set(panel_ids) != set(required_ids):
                        return None

            final_found = latest or found
            return {
                'result': {
                    'success': True,
                    'transport_timeout_reconciled': True,
                    'inbound_ids': (required_ids if mode == 'manual' else (panel_ids or required_ids)),
                },
                'found': final_found,
                'panel_email': panel_email,
                'matched_identifier': panel_email,
                'transport_timeout_reconciled': True,
            }
        finally:
            await xui.close()

    async def renew_reseller_client_any(
        self,
        server: Server,
        identifiers: list[str | None] | tuple[str | None, ...],
        total_gb: float,
        expire_days: int,
        *,
        inbound_mode: str = 'automatic',
        inbound_ids: list[int] | None = None,
    ):
        """Renew a reseller client using that reseller's inbound policy.

        Automatic mode resolves every currently active panel inbound at renewal
        time. Manual mode reasserts only the administrator-selected IDs and
        removes extra memberships so the reseller remains restricted. Sanaei may
        detach memberships when an expired client is disabled, therefore the
        selected scope is always re-applied after enable.

        A Sanaei ReadTimeout is ambiguous: the panel can commit the renewal and
        close the HTTP response late. We therefore reconcile the live state before
        retrying. At most one complete retry is attempted, and a raw httpx timeout
        is never exposed to the reseller flow.
        """
        last_error: BaseException | None = None
        for attempt in range(2):
            try:
                return await self.reset_client_plan_any(
                    server,
                    identifiers,
                    total_gb,
                    expire_days,
                    inbound_ids=list(inbound_ids or []),
                    inbound_mode=inbound_mode,
                    current_inbound_ids=[],
                )
            except Exception as exc:
                if not self._is_transient_panel_error(exc):
                    raise
                last_error = exc
                try:
                    reconciled = await self._reconcile_reseller_renew_after_timeout(
                        server, identifiers, total_gb, expire_days, inbound_mode=inbound_mode, inbound_ids=list(inbound_ids or [])
                    )
                except Exception as reconcile_exc:
                    if not self._is_transient_panel_error(reconcile_exc):
                        raise
                    reconciled = None
                    last_error = reconcile_exc
                if reconciled:
                    return reconciled
                if attempt == 0:
                    await asyncio.sleep(0.8)
                    continue

        # One last read is safer than reporting failure immediately after the
        # retry timeout because the second POST may also have committed remotely.
        try:
            reconciled = await self._reconcile_reseller_renew_after_timeout(
                server, identifiers, total_gb, expire_days, inbound_mode=inbound_mode, inbound_ids=list(inbound_ids or [])
            )
        except SanaeiNodeApplyUnconfirmed:
            raise
        except Exception:
            reconciled = None
        if reconciled:
            return reconciled
        detail = f'{type(last_error).__name__}: {last_error}' if last_error else 'unknown transport timeout'
        raise RuntimeError(
            'X-UI reseller renewal could not be confirmed after a temporary panel timeout. '
            'No reseller quota is committed on this failure; retry the renewal after checking panel connectivity. '
            f'Last transport error: {detail}'
        ) from last_error

    async def reset_client_plan_any(
        self,
        server: Server,
        identifiers: list[str | None] | tuple[str | None, ...],
        total_gb: float,
        expire_days: int,
        *,
        inbound_ids: list[int] | None = None,
        inbound_mode: str = 'manual',
        current_inbound_ids: list[int] | None = None,
    ):
        """Reset/renew a client after resolving its real panel email.

        3x-ui updates are safest when addressed by the real panel email.  The
        bot database may contain username/subId/UUID/link values from older
        versions, so we resolve first and then call reset_client_plan with the
        panel email.
        """
        tokens = self._identifier_tokens(identifiers)
        if not tokens:
            raise RuntimeError('X-UI client identifier is empty')
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            found = await xui.find_client_by_identifiers(tokens)
            if not found or not found.get('client'):
                raise RuntimeError('X-UI client not found on panel. Checked identifiers: ' + ', '.join(tokens[:6]))
            client = found.get('client') or {}
            panel_email = self._safe_text(client.get('email')) or tokens[0]
            panel_inbound_ids = found.get('inbound_ids') or []
            preserve_hint = []
            for item in [*panel_inbound_ids, *(current_inbound_ids or [])]:
                try:
                    iid = int(item)
                except Exception:
                    continue
                if iid > 0 and iid not in preserve_hint:
                    preserve_hint.append(iid)
            mode = 'manual' if str(inbound_mode or '').strip().lower() == 'manual' else 'automatic'
            renewal_inbound_ids = await self._renewal_inbound_ids(
                xui,
                server,
                mode=mode,
                configured_ids=inbound_ids,
            )
            result = await xui.reset_client_plan(
                panel_email,
                total_gb,
                expire_days,
                inbound_ids=renewal_inbound_ids,
                current_inbound_ids_hint=preserve_hint,
                exact_inbound_scope=(mode == 'manual'),
            )
            after = await xui.find_client(panel_email) or found
            return {
                'result': result,
                'found': after,
                'panel_email': panel_email,
                'matched_identifier': panel_email,
            }
        finally:
            await xui.close()

    async def revoke_and_new_link(self, server: Server, email: str):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            updated = await xui.rotate_client_uuid(email)
            client = updated.get('client') or {}
            sub_id = client.get('subId') or client.get('sub_id')
            uuid_val = self._safe_uuid(client.get('uuid'), client.get('id'), client.get('password'), client.get('auth'))
            # rotate_client_uuid already returned the verified panel readback.
            # A second lookup can fail or replace it with a stale replica.
            # Rotate always returns the regular subscription. My Configs may
            # replace it with Happ only if the purchased plan requires it.
            new_link = self.build_subscription_link(server, sub_id, email)
            return {'uuid': self._safe_uuid(uuid_val), 'sub_id': self._safe_text(sub_id), 'sub_link': new_link}
        finally: await xui.close()


    async def get_online_clients(self, server: Server) -> list[str]:
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.get_online_clients()
        finally: await xui.close()


    async def set_client_quota(self, server, email, quota_bytes, enabled=False, *, expire_at=None):
        """Edit only quota/status/optional expiry; preserve UUID, link and traffic."""
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            found = await xui.find_client(email)
            client = dict((found or {}).get('client') or {})
            if not client: raise RuntimeError('X-UI client not found')
            client['totalGB'] = int(quota_bytes)
            client['enable'] = bool(enabled)
            if expire_at is not None: client['expiryTime'] = int(expire_at.timestamp() * 1000)
            return await xui.update_client(email, client, inbound_ids=(found or {}).get('inbound_ids'))
        finally: await xui.close()

    async def set_client_enabled(self, server: Server, email: str, enabled: bool):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.set_client_enabled(email, enabled)
        finally: await xui.close()

    async def delete_client(self, server: Server, *identifiers: str | None):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.delete_client(*identifiers)
        finally: await xui.close()

    async def renew_client_on_plan(self, server: Server, plan: Plan, email: str, current_inbound_ids: list[int] | None = None):
        """Renew a public service and rebuild its plan inbound scope.

        Sanaei/3x-ui may remove every membership when an expired client becomes
        disabled. Renewal therefore reasserts the plan scope after enabling:
        manual plans use exactly the administrator-selected IDs, while automatic
        plans fetch every currently active inbound directly from the panel.
        Existing extra memberships are never detached.
        """
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            mode = self._plan_inbound_mode(plan)
            renewal_inbound_ids = await self._renewal_inbound_ids(
                xui,
                server,
                mode=mode,
                configured_ids=self._configured_inbound_ids(server, plan),
            )
            result = await xui.reset_client_plan(
                email,
                0 if bool(getattr(plan,'is_unlimited',False)) else plan.volume_gb,
                plan.duration_days,
                inbound_ids=renewal_inbound_ids,
                current_inbound_ids_hint=current_inbound_ids,
                limit_hwid=self._plan_hwid_limit(plan),
            )
            # Reassert the plan group after every renewal/change-plan. Expired
            # Sanaei clients can lose ancillary memberships while disabled, and
            # a change-plan must move the client to the new plan's configured
            # group when one is selected.
            await self._apply_plan_group(xui, email, self._plan_group_name(plan), clear_if_empty=True)
            return result
        finally:
            await xui.close()

    async def reset_client_plan(self, server: Server, email: str, total_gb: float, expire_days: int, inbound_ids: list[int] | None = None, current_inbound_ids: list[int] | None = None, *, limit_hwid: int | None = None):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.reset_client_plan(
                email,
                total_gb,
                expire_days,
                inbound_ids=inbound_ids,
                current_inbound_ids_hint=current_inbound_ids,
                limit_hwid=limit_hwid,
            )
        finally: await xui.close()

    async def get_client_hwids(self, server: Server, email: str) -> dict:
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            found = await xui.find_client(email)
            client = dict((found or {}).get('client') or {})
            panel_email = self._safe_text(client.get('email')) or self._safe_text(email)
            if not panel_email:
                raise RuntimeError('X-UI client not found')
            devices = await xui.get_client_hwids(panel_email)
            try:
                limit = max(int(client.get('limitHwid') or 0), 0)
            except Exception:
                limit = 0
            used = len(devices)
            return {
                'email': panel_email,
                'limit': limit,
                'used': used,
                'remaining': max(limit - used, 0) if limit > 0 else None,
                'devices': devices,
            }
        finally:
            await xui.close()

    async def clear_client_hwids(self, server: Server, email: str):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            return await xui.clear_client_hwids(email)
        finally:
            await xui.close()

    async def delete_client_hwid(self, server: Server, email: str, hwid_id: int):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            return await xui.delete_client_hwid(email, hwid_id)
        finally:
            await xui.close()

    async def set_client_hwid_limit(self, server: Server, email: str, limit_hwid: int):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login():
                raise RuntimeError('X-UI login failed')
            return await xui.set_client_hwid_limit(email, limit_hwid)
        finally:
            await xui.close()

    async def sync_plan_hwid_limit(self, plan_id: int) -> dict:
        """Propagate a plan HWID cap to all currently active 3x-ui clients.

        Sanaei 3.8.0 supports ``limitHwid`` in ``bulkAdjust``.  Updating a plan
        therefore costs one authenticated bulk request per X-UI server (chunked
        for very large plans) instead of one request per subscriber.  New and
        renewed services already inherit the same plan value separately.
        """
        from sqlalchemy import select
        from app.database.session import SessionLocal
        from app.database.models import ClientService

        try:
            pid = int(plan_id)
        except Exception as exc:
            raise RuntimeError('Invalid plan id') from exc

        async with SessionLocal() as session:
            plan = await session.get(Plan, pid)
            if not plan:
                raise RuntimeError('Plan not found')
            limit = self._plan_hwid_limit(plan)
            services = (await session.execute(
                select(ClientService).where(
                    ClientService.plan_id == pid,
                    ClientService.is_active == True,
                )
            )).scalars().all()
            server_ids = {int(s.server_id) for s in services if getattr(s, 'server_id', None)}
            servers = {}
            if server_ids:
                rows = (await session.execute(select(Server).where(Server.id.in_(server_ids)))).scalars().all()
                servers = {int(row.id): row for row in rows}

        grouped: dict[int, list[str]] = {}
        for service in services:
            sid = int(getattr(service, 'server_id', 0) or 0)
            server = servers.get(sid)
            if not server or str(getattr(server, 'server_type', '') or '').lower() != 'xui':
                continue
            email = self._safe_text(getattr(service, 'xui_email', None)) or self._safe_text(getattr(service, 'client_username', None))
            if email and email not in grouped.setdefault(sid, []):
                grouped[sid].append(email)

        result = {'plan_id': pid, 'limit': limit, 'servers': 0, 'clients': 0, 'errors': []}
        semaphore = asyncio.Semaphore(4)

        async def sync_server(sid: int, emails: list[str]):
            server = servers[sid]
            async with semaphore:
                xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
                try:
                    if not await xui.login():
                        raise RuntimeError('X-UI login failed')
                    # Keep payloads modest while still taking advantage of v3.8.0 bulkAdjust.
                    for start in range(0, len(emails), 200):
                        batch = emails[start:start + 200]
                        if batch:
                            await xui.bulk_adjust_clients(batch, limit_hwid=limit)
                    return sid, len(emails), None
                except Exception as exc:
                    return sid, 0, f'{type(exc).__name__}: {exc}'
                finally:
                    await xui.close()

        if grouped:
            rows = await asyncio.gather(*(sync_server(sid, emails) for sid, emails in grouped.items()))
            for sid, count, error in rows:
                if error:
                    result['errors'].append({'server_id': sid, 'error': error})
                else:
                    result['servers'] += 1
                    result['clients'] += count
        return result

    async def add_client_volume(self, server: Server, email: str, add_gb: float):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.add_client_volume(email, add_gb)
        finally: await xui.close()

    async def add_client_days(self, server: Server, email: str, add_days: int):
        xui = XUIClient(server.panel_url, server.username, decrypt_text(server.password_encrypted))
        try:
            if not await xui.login(): raise RuntimeError('X-UI login failed')
            return await xui.add_client_days(email, add_days)
        finally: await xui.close()


    async def reset_hwid_and_rotate(self, server: Server, email: str) -> dict:
        await self.clear_client_hwids(server, email)
        return await self.revoke_and_new_link(server, email)
