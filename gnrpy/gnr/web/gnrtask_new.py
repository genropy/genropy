#-*- coding: utf-8 -*-
#--------------------------------------------------------------------------
# package                : GenroPy web - see LICENSE for details
# module gnr.web.gnrtask : core module for genropy web framework
# Copyright (c)          : 2025 Softwell Srl - Milano
#--------------------------------------------------------------------------
# This library is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 2.1 of the License, or (at your option) any later version.

# This library is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# Lesser General Public License for more details.

# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA

# Copyright (c) 2025 Softwell.

import os
import uuid
import requests
import json
import socket
import signal
import threading
import contextlib
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from collections import defaultdict
from typing import Any

from gnr.web.gnrwebpage_proxy.frontend.basepagetemplate import PageBuilder
import aiohttp
import asyncio
from aiohttp import web
from concurrent.futures import ProcessPoolExecutor

from gnr.core.gnrbag import Bag
from gnr.core.gnrdatetime import localnow
from gnr.app.gnrapp import GnrApp
from gnr.web.gnrwsgisite import GnrWsgiSite
from gnr.web import logger

GNR_SCHEDULER_PORT=int(os.environ.get("GNR_SCHEDULER_PORT", "14951"))
GNR_SCHEDULER_HOST=os.environ.get("GNR_SCHEDULER_HOST", "127.0.0.1")
GNR_SCHEDULER_URL=os.environ.get("GNR_SCHEDULER_URL", f"http://{GNR_SCHEDULER_HOST}:{GNR_SCHEDULER_PORT}")


SCHEDULER_RUN_INTERVAL = 1
RETRY_LIMIT = 3 # amount of attempt in execution retries
NOTIFY_ALIVE_INTERVAL = 2
ACK_TIMEOUT = NOTIFY_ALIVE_INTERVAL * 3 # general timeout from worker
WORKER_ID_PREFIX = "gnrworker"


def build_worker_id(hostname, pid):
    """Return the default worker id, gnrworker-<hostname>-<pid>"""
    return f"{WORKER_ID_PREFIX}-{hostname}-{pid}"


def parse_worker_id(worker_id):
    """Split a worker id into (hostname, pid).

    The hostname may contain hyphens, so the pid is taken from the right.
    A custom id (GNR_WORKER_ID) that does not follow the default format
    is returned whole as the hostname, with an empty pid.
    """
    prefix = f"{WORKER_ID_PREFIX}-"
    if worker_id.startswith(prefix):
        hostname, sep, pid = worker_id[len(prefix):].rpartition("-")
        if sep and hostname and pid.isdigit():
            return hostname, pid
    return worker_id, ""


class GnrTaskSchedulerClient:
    """
    A simple object that wraps scheduler APIs synchronously,
    useful for UI/cli interaction without implementing
    the current communication protocol
    """
    def __init__(self, url=None):
        self.url = url and url or GNR_SCHEDULER_URL

    def _call(self, uri, params=None):
        try:
            r = requests.get(f"{self.url}/{uri}", params=params)
            if not r.ok:
                raise Exception(f"Scheduler request error on URI /{uri}: {r.reason}")
            return r
        except Exception as e:
            logger.error("Error contacting scheduler: %s", e)
            raise

    def stop_run(self, run_id):
        """
        Request stop for task execution with run_id
        """
        return self._call("stop_run", dict(run_id=run_id))
    
    def execute(self, table, action,
                parameters,
                user, domain,
                worker_code=None,
                attime=None):
        """
        Insert in scheduler queue a single manual
        task execution, without using the Task table.
        """
        return self._call("execute", dict(table=table,
                                          action=action,
                                          parameters=parameters,
                                          user=user,
                                          domain=domain,
                                          worker_code=None,
                                          attime=None)
                          )
                          
    def update_task(self, record):
        """
        Manually update a task in the scheduler
        configuration
        """
        return self._call("update_task", dict(record=record))

        
    def reload(self, domain=None):
        """
        Reload the whole task configuration.

        If a domain is passed, just reload it. Otherwise reload
        them all.
        
        """
        return self._call("reload", dict(domain=domain))

    def status(self):
        """
        Retrieve the current status of queue, scheduler, workers etc
        """
        r = self._call("status")
        if r.ok:
            return r.json() or r.reason

    def empty_queue(self, queue_name):
        """
        Empty the named queue
        """
        return self._call("empty_queue", dict(queue_name=queue_name))
    
    def gen_fake(self, quantity):
        """
        Generate a :quantity items in the queue
        """
        return self._call("gen_fake", dict(quantity=quantity))

@dataclass
class GnrTask:
    name: str
    action: str
    db: Any 
    table_name: Any
    schedule: dict
    task_id: str = None
    user: str = None
    domain: str = None
    saved_query_code: str = None
    parameters: Any = None
    queue_name: str = None
    
    def __post_init__(self):
        self.queue_name = self.queue_name if self.queue_name else "general"

    def is_due(self, timestamp=None, last_scheduled_ts=None):
        """
        Compute if the task is to be executed
        """
        if not timestamp:
            # The month/day/hour/minute entries of the schedule are local wall
            # clock time as entered by the user, so they must be compared
            # against a timestamp carrying the local offset. last_scheduled_ts
            # stays UTC: it is the same instant, just written with a different
            # offset, so the frequency branch below is unaffected.
            timestamp = localnow()

        result = []
                
        if self.schedule.get("run_asap"):
            return '*'

        if self.schedule.get("frequency", None):
            if last_scheduled_ts is None:
                return '*'
            if last_scheduled_ts.utcoffset() is None:
                last_scheduled_ts = last_scheduled_ts.replace(tzinfo=timezone.utc)
            else:
                last_scheduled_ts = last_scheduled_ts.astimezone(timezone.utc)
            if (timestamp - last_scheduled_ts).total_seconds() / 60 >= self.schedule.get('frequency'):
                return '*'
            else:
                return False
            
        if not self.schedule.get("minute"):
            return False

        months =  list(map(int, self.schedule.get('month').split(','))) if self.schedule.get('month') else range(1,13)
        days = list(map(int, self.schedule.get('day').split(','))) if self.schedule.get('day') else range(1,32)
        hours = list(map(int, self.schedule.get('hour').split(','))) if self.schedule.get('hour') else range(0,24)
        minutes = list(map(int, self.schedule.get('minute').split(','))) if self.schedule.get('minute') else range(0,60)

        hm = []
        for h in hours:
            for m in minutes:
                hm.append(h*60+m)
        y, m, d = timestamp.year, timestamp.month, timestamp.day
        h, minutes = timestamp.hour, timestamp.minute
        if m not in months or d not in days:
            return False
        curr_hm = h*60+minutes
        hmlist = [g for g in hm if g<=curr_hm]
        if not hmlist:
            return False
        key_hm = max(hmlist)
        result = '-'.join([str(y),str(m),str(d),str(int(key_hm/60)),str(key_hm%60)])
        return result


# Below the worker's 30 s /next-task client timeout: aiohttp keeps running a handler
# whose client has gone, and that handler would take the next run.
NEXT_TASK_TIMEOUT = 20


class GnrTaskScheduler:
    """
    ASyncio application which load the scheduling configuration and
    organize the queue to be served to workers. Responsible to
    compute and put the task in the queue when due.

    Export dashboard and a simple API to control the process
    
    """
    def __init__(self, sitename, host, port):
        self.sitename = sitename
        self.host = host and host or GNR_SCHEDULER_HOST
        self.port = port and port or GNR_SCHEDULER_PORT

        self.app = GnrApp(
            self.sitename,
            enabled_packages=['gnrcore:sys', 'gnrcore:adm']
        )
        self.db = self.app.db
        self.tasktbl = self.db.table("sys.task")
        self.exectbl = self.db.table("sys.task_execution")
        self.startup_time = datetime.now(timezone.utc)
        
        def async_queue_gen():
            return asyncio.Queue()
        
        self.queues = defaultdict(async_queue_gen)
        
        self.pending_ack = {}
        self.failed_tasks = []
        self.workers = dict()
        self.stale_workers = dict()
        self.tasks = {}  # Loaded tasks from DB or mock
        self.dump_file_name = "gnr_scheduler_queue_dump.json"

    async def load_configuration(self, triggered=False, domain=None):
        """
        Reload the task configuration. If a domain is passed, just reload the single
        one if the deploy is a multi-domain one, otherwise reload them all.
        If single domain, ignores it.
        """
        if triggered:
            logger.info("Triggered scheduler configuration loading")

        # FIXME: check if the application is multidb first, and report
        # if a domain as been supplied in a mono-db context.
        if domain:
            logger.info("Loading scheduler configuration for domain %s", domain)
        else:
            logger.info("Loading scheduler configuration")

        # FIXME: should be loop over a list of databases to load the tasks?
        all_tasks = self.tasktbl.query("*,parameters", where='$stopped IS NOT TRUE').fetch()
        # FIXME: the db can be provided by the task table when
        # running in a multi-workspace environment
        schedule_keys = ['run_asap','month','day','hour','minute','frequency']
        self.tasks = {}
        for x in all_tasks:
            schedule = {k: x.get(k, None) for k in schedule_keys}
            self.tasks[x['id']] = [GnrTask(name=x['task_name'],
                                           action=x['command'],
                                           db=self.db.dbname,
                                           table_name=x['table_name'],
                                           schedule=schedule,
                                           task_id=x['id'],
                                           saved_query_code=x['saved_query_code'],
                                           parameters=x['parameters']),
                                   x['last_scheduled_ts']]
        
    async def complete_task(self, task_id, run_id=None):
        """
        Close the acknowledged run and record the task last execution.
        The task may have been stopped or deleted while running, so the
        in-memory schedule is not consulted: a missing row is left alone.
        """
        logger.info("Task %s completed, saving", task_id)
        end_ts = datetime.now(timezone.utc)
        self.exectbl.batchUpdate(dict(end_ts=end_ts), pkey=run_id)
        self.tasktbl.batchUpdate(dict(last_execution_ts=end_ts), pkey=task_id)
        self.db.commit()
            
    async def start_service(self):
        await self.load_configuration()
        await self.load_queue_from_disk()
        logger.info(f"Starting scheduler on {self.host}:{self.port} - dashboard http://{self.host}:{self.port}")
        
        asyncio.create_task(self.schedule_loop())
        asyncio.create_task(self.retry_monitor())


    async def shutdown_scheduler(self):
        logger.info("Scheduler is shutting down")
        await self.dump_queue_to_disk()
        logger.info("Scheduler shutdown complete")
        
    async def dump_queue_to_disk(self):
        try:
            items = []
            for queue_name, queue in self.queues.items():
                while not queue.empty():
                    items.append(queue.get_nowait())
            with open(self.dump_file_name, "w") as f:
                json.dump(items, f)
            for item in items:
                await self.queues[item.get("queue_name")].put(item)  # Restore after peeking
            logger.info(f"Dumped {len(items)} pending queued tasks to disk.")
        except Exception as e:
            raise
            logger.error(f"Failed to dump queue: {e}")

    async def load_queue_from_disk(self):
        try:
            if os.path.exists(self.dump_file_name):
                with open(self.dump_file_name) as f:
                    items = json.load(f)
                for item in items:
                    await self.queues[item['queue_name']].put(item)
                logger.info(f"Loaded {len(items)} pending tasks from disk.")
                os.remove(self.dump_file_name)
        except Exception as e:
            logger.error(f"Failed to load queue: {e}")

    async def retry_monitor(self):
        while True:
            logger.debug("Checking for tasks needing retry...")
            now = datetime.now(timezone.utc)
            for task_id, (task, sent_time, retries, worker_id) in list(self.pending_ack.items()):     
                if worker_id not in self.workers or (now - self.workers[worker_id]['lastseen']).total_seconds() > ACK_TIMEOUT \
                        or self.lost_by_worker(task_id, sent_time, worker_id):
                    if retries < RETRY_LIMIT:
                        logger.info("Retrying task %s (%s)", task['task_id'], task['run_id'])
                        await self.queues[task['queue_name']].put(task)
                        self.pending_ack[task_id] = (task, datetime.now(timezone.utc), retries + 1, None)
                    else:
                        logger.error("Task %s (%s) failed after %s retries", task['task_id'], task['run_id'], RETRY_LIMIT)
                        self.failed_tasks.append(task)
                        del self.pending_ack[task_id]
            await asyncio.sleep(SCHEDULER_RUN_INTERVAL*2)
            
    def lost_by_worker(self, run_id, sent_time, worker_id):
        worker = self.workers.get(worker_id)
        if not worker or 'inflight' not in worker:
            return False
        inflight, reported = worker['inflight']
        return run_id not in inflight and (reported - sent_time).total_seconds() > ACK_TIMEOUT

    async def empty_queue(self, queue_name):
        # safer way to empty the queue is to just replace
        # the referenced object holding the queue
        # with a new empty one, since there is no clear()
        # we'd have to empty the queue manually requesting
        # all content
        self.queues[queue_name] = asyncio.Queue()

    async def put_task_in_queue(self, task_id, task):
        now = datetime.now(timezone.utc)
        self.tasks[task_id][1] = now

        # update the last scheduled ts for task
        task_record = self.tasktbl.record(task_id).output('dict')
        self.tasktbl.update(dict(last_scheduled_ts=datetime.now(timezone.utc)),
                            task_record)

        # insert a new execution log record
        exec_record = {
            "task_id": task_id,
            "start_ts": now,
        }
        exec_q = self.exectbl.insert(exec_record)
        # commit both entries
        self.exectbl.db.commit()
        
        task_instance = {
            "run_id": exec_q['id'],
            "task_id": task_id,
            "payload": asdict(task),
            "queue_name": task.queue_name
        }
        logger.info("Scheduling task '%s' (%s - %s)",
                    task, task_id, task_instance['run_id'])
                    
        await self.queues[task.queue_name].put(task_instance)
        
    async def schedule_loop(self):
        while True:
            logger.debug("Checking for next schedule...")
            for task_id, task in self.tasks.items():
                if task[0].is_due(last_scheduled_ts=task[1]):
                    try:
                        await self.put_task_in_queue(task_id, task[0])
                    except Exception as e:
                        logger.error("Unable to schedule task %s - %s", task_id, e)
            await asyncio.sleep(SCHEDULER_RUN_INTERVAL)

    def worker_alive(self, worker_id, queue_name):
        if worker_id not in self.workers:
            self.workers[worker_id] = {"lastseen": datetime.now(timezone.utc),
                                       "worked_tasks": 0,
                                       "queue_name": queue_name}
        else:
            self.workers[worker_id]["lastseen"] = datetime.now(timezone.utc)
        
        
    async def next_task(self, request):
        worker_id = request.query.get("worker_id")
        queue_name = request.query.get("queue_name")
        if worker_id:
            self.worker_alive(worker_id, queue_name)
            logger.info("Worker %s (queue %s) connected", worker_id, queue_name)
            try:
                task = await asyncio.wait_for(self.queues[queue_name].get(),
                                              timeout=NEXT_TASK_TIMEOUT)
            except asyncio.TimeoutError:
                return web.Response(status=204)
            self.workers[worker_id]["worked_tasks"] += 1
            self.pending_ack[task["run_id"]] = (task, datetime.now(timezone.utc), 0, worker_id)
            return web.json_response(task)

    async def acknowledge(self, request):
        data = await request.json()
        run_id = data.get("run_id")
        
        if run_id in self.pending_ack:
            logger.info("Task run %s acknowledged", run_id)
            # update the task
            ack_run = self.pending_ack.pop(run_id)
            await self.complete_task(ack_run[0]['task_id'], run_id=run_id)
            return web.json_response({"status": "acknowledged"})
        return web.json_response({"status": "unknown task"}, status=400)

    async def schedule_single_execution(self, task_def):
        task_name = task_def.get("task_name", f"Manual exec on {task_def.get('table')}")
        task = GnrTask(
            name=task_name,
            db=task_def.get('domain'),
            action=task_def.get('action'),
            table=task_def.get('table'),
            schedule={},
            parameters=task_def.get('parameters'),
            queue_name=task_def.get('worker_code')
        )
        logger.info("New manually scheduled task: %s", task)
        task_id = str(uuid.uuid4())
        self.tasks[None] = [task, None]
        await self.put_task_in_queue(None, task)

        #new_task = GnrTask(db=self.db,
        #                   table=self.tasktbl, task_id=None)
        #    self.put_task_in_queue(task_id, task)
        return "ok"
    
    async def dashboard(self, request):
        payload = self._get_status()
        return web.Response(
            text=self._render_dashboard(payload),
            content_type="text/html"
        )

    def _render_dashboard(self, payload):
        builder = PageBuilder()
        head = builder.head
        body = builder.body

        head.child('meta', charset='utf-8')
        head.child('meta', name='viewport',
                   _content='width=device-width, initial-scale=1')
        head.child('title', content='Gnr Scheduler Dashboard')
        head.child(
            'link',
            href='https://cdn.jsdelivr.net/npm/bootstrap@5.3.6/dist/css/bootstrap.min.css',
            rel='stylesheet',
            integrity='sha384-4Q6Gf2aSP4eDXB8Miphtr37CMZZQ5oXLH2yaXMJ2w8e2ZtHTl7GptT4jmndRuHDT',
            crossorigin='anonymous',
        )
        head.child('script',
                   content='setInterval(function () { location.reload(); }, 2000);')

        container = body.child('div', _class='container')
        container.child('h1', content='Gnr Scheduler Dashboard')

        # ---- Status -----------------------------------------------------
        container.child('h2', content='Status')
        status_tbody = container.child('table', _class='table').child('tbody')
        row1 = status_tbody.child('tr')
        row1.child('th', content='Startup time')
        row1.child('td', content=str(payload['startup_time']))
        row1.child('th', content='Server time')
        row1.child('td', content=str(payload['scheduler_current_time']))
        row1.child('th', content='Uptime')
        row1.child('td', content=str(payload['server_uptime']))
        row2 = status_tbody.child('tr')
        row2.child('th', content='Total tasks')
        row2.child('td', content=str(payload['total_tasks']))
        row2.child('th', content='Total queue size')
        row2.child('td', content=str(payload['total_queue_size']))

        # ---- Queue details ----------------------------------------------
        container.child('h2', content='Queue details')
        self._table(container, ['Queue', 'Items'],
                    [(name, size) for name, size in payload['queues_sizes'].items()])

        # ---- Running workers --------------------------------------------
        container.child('h2', content='Running workers')
        workers = payload['workers']
        if workers:
            self._table(container,
                        ['Worker ID', 'Queue', 'Last seen', 'Worked tasks'],
                        [(wid, w['queue_name'], w['lastseen'], w['worked_tasks'])
                         for wid, w in workers.items()])
        else:
            container.child('div', _class='alert alert-danger', role='alert',
                            content='No workers connected!')

        # ---- Pending Acknowledgements -----------------------------------
        container.child('h2', content='Pending Acknowledgements')
        pending = payload['pending']
        if pending:
            self._table(container, ['Queue', 'Run ID', 'Since'],
                        [(v[0]['queue_name'], k, v[1])
                         for k, v in pending.items()])
        else:
            container.child('div', _class='alert alert-success', role='alert',
                            content='No pending acks')

        # ---- Failed tasks -----------------------------------------------
        container.child('h2', content='Failed tasks')
        failed = payload['failed']
        if failed:
            self._table(container, ['Queue', 'Task Id', 'Run id'],
                        [(a['queue_name'], a['task_id'], a['run_id'])
                         for a in failed])
        else:
            container.child('div', _class='alert alert-success', role='alert',
                            content='No failed tasks.')

        return builder.toHtml()

    @staticmethod
    def _table(parent, headers, rows):
        table = parent.child('table', _class='table')
        thead_tr = table.child('thead').child('tr')
        for h in headers:
            thead_tr.child('th', scope='col', content=h)
        tbody = table.child('tbody')
        for row in rows:
            tr = tbody.child('tr')
            for cell in row:
                tr.child('td', content=str(cell))

    def _get_status(self):
        now = datetime.now(timezone.utc)
        return {
            "total_tasks": len(self.tasks),
            "total_queue_size": sum([x.qsize() for x in self.queues.values()]),
            "queues_sizes": {k: v.qsize() for k,v in self.queues.items()},
            "workers": self.workers,
            "workers_total": len(self.workers),
            "pending": self.pending_ack,
            "failed": self.failed_tasks,
            "scheduler_current_time": now,
            "startup_time": self.startup_time,
            "server_uptime": now - self.startup_time

        }



    async def api_worker_alive(self, request):
        worker_id = request.query.get("worker_id")
        queue_name = request.query.get("queue_name")
        logger.debug(f"Worker %s/%s is alive", worker_id, queue_name)
        self.worker_alive(worker_id, queue_name)
        if worker_id in self.workers and request.query.get("inflight"):
            self.workers[worker_id]["inflight"] = (set(request.query.getall("run_id", [])),
                                                   datetime.now(timezone.utc))
        return web.json_response(dict(status="ack"))
    
    async def api_worker_leave(self, request):
        """
        Endpoint for workers telling us they're quitting the job.

        It just remove the worker from the monitoring list.
        """
        worker_id = request.query.get("worker_id")
        if worker_id and worker_id in self.workers:
            logger.info("Worker %s disconnected", worker_id)
            self.workers.pop(worker_id)
        return web.json_response(dict(status="bye"))

    async def api_execute(self, request):
        # immediately execute a task
        r = await self.schedule_single_execution(request.query)
        return web.Response(text=r,
                            content_type="text/plain")
    
    async def api_stop_run(self, request):
        # TBD
        return web.Response(text="ok",
                            content_type="text/plain")
        
    async def api_metrics(self, request):
        return web.Response(text="\n".join(f"{k} {v}" for k, v in self._get_status().items() if k != 'workers'),
                            content_type="text/plain")

    async def api_status(self, request):
        return web.Response(text=json.dumps(self._get_status(), default=str),
                            content_type="application/json")

    async def api_update_task(self, request):
        """
        Receive a new task definition when a task is updated/inserted
        """
        pass
    
    async def api_reload(self, request):
        domain = request.query.get("domain", None)
        await self.load_configuration(triggered=True, domain=domain)
        return web.json_response({"reload": "requested"})
    
    async def api_empty_queue(self, request):
        queue = request.query.get("queue_name", "general")
        r = await self.empty_queue(queue)
        # check for r and raise http error
        return web.Response(text="OK", content_type="text/plain")

    async def api_gen_fake(self, request):
        for x in range(int(request.query.get("quantity"))):
            for task_id, task in self.tasks.items():
                await self.put_task_in_queue(task_id, task)
           
        return web.Response(text="OK", content_type="text/plain")
    
    
    def create_app(self):
        app = web.Application()
        app.on_shutdown.append(lambda app: self.shutdown_scheduler())
        app.add_routes([
            web.get("/execute", self.api_execute),
            web.get("/stop_run", self.api_stop_run),
            web.get("/reload", self.api_reload),
            web.get("/empty_queue", self.api_empty_queue),
            web.get("/gen_fake", self.api_gen_fake),
            web.get("/next-task", self.next_task),
            web.get("/leave", self.api_worker_leave),
            web.get("/alive", self.api_worker_alive),
            web.post("/ack", self.acknowledge),
            web.get("/", self.dashboard),
            web.get("/metrics", self.api_metrics),
            web.get("/status", self.api_status),
        ])
        app.on_startup.append(lambda app: self.start_service())
        return app
    
    def start(self):
        logger.info("Starting Task Scheduler for site: %s", self.sitename)
        web.run_app(self.create_app(), host=self.host, port=self.port)


############ WORKER CODE #####################################

def execute_task(sitename, task):
    app = GnrApp(sitename, enabled_packages=['gnrcore:sys', 'gnrcore:adm'])
    # task.db contains the name of the database
    db = app.db
    site = GnrWsgiSite(sitename)
    tasktbl = db.table("sys.task")
    logger.info("Executing %s - run %s", task['task_id'] ,task['run_id'])    

    page = site.dummyPage
    site.currentPage = page
    try:
        page._db = None
        page.db
        record = task['payload'] #{x[0]:x[1] for x in task['payload']}
        task_class = tasktbl.getBtcClass(table=record['table_name'],
                                         command=record['action'],
                                         page=page
                                         )
        if task_class:
            task_obj = task_class(page=page, resource_table=page.db.table(record['table_name']),
                                  batch_selection_savedQuery=record['saved_query_code'])
            task_params = record.get('parameters', {})
            with db.tempEnv(connectionName="execution"):
                logger.info("Executing task %s - %s",
                            record['table_name'],
                            record['action'])
                task_obj(parameters=Bag(task_params),task_execution_record=record)
        else:
            logger.error("Can't find task class for command %s", record['action'])
    finally:
        # currentPage is thread local: an exception raised by the task must not
        # leave this executor thread's entry behind forever (#379/#380)
        site.currentPage = None

    try:
        with requests.Session() as session:
            resp = session.post(f"{GNR_SCHEDULER_URL}/ack", json={"run_id": task["run_id"]})
            if resp:
                logger.info("Acknowledged run %s, response %s", task['run_id'], resp.text)
    except Exception as e:
        logger.exception(e)
        logger.error("Failed to acknowledge task run %s: %s", task['run_id'], e)
        
class GnrTaskWorker:
    """
    Asyncio application which polls the schedulers queue, and execute
    the task when found in the queue. Can poll only specific queues if needed,
    otherwise it will consume the general queue.

    The execution is synchronous within the single worker process.
    """
    def __init__(self, sitename, queue_name=None, processes=1):
        self.processes = processes
        self.worker_id = os.environ.get("GNR_WORKER_ID", build_worker_id(socket.getfqdn(), os.getpid()))
        self.queue_name = queue_name or os.environ.get("GNR_WORKER_QUEUE_NAME", "general")
        self.sitename = sitename
        self.site = GnrWsgiSite(self.sitename)
        self.scheduler_url = GNR_SCHEDULER_URL

        self.app = GnrApp(self.sitename, enabled_packages=['gnrcore:sys', 'gnrcore:adm'])
        self.db = self.app.db

        self.loop = None
        self.stop_evt = threading.Event()
        # the local queue has the size of the maximum
        # executor process, otherwise the first worker in a cluster
        # will get all the tasks
        self.tasks_q = asyncio.Queue(maxsize=self.processes)
        self.inflight = set()
        self.process_pool = None

    def get_task_table(self, domain=None):
        if domain:
            # FIXME: get the table from the correct dbstore
            return self.db.table("sys.task")
        else:
            return self.db.table("sys.task")

    def _notify_alive(self, inflight):
        with requests.Session() as session:
            try:
                logger.debug("Pinging scheduler")
                resp = session.get(
                    f"{self.scheduler_url}/alive",
                    params={"worker_id": self.worker_id, "queue_name": self.queue_name,
                            "inflight": 1, "run_id": inflight},
                    timeout=NOTIFY_ALIVE_INTERVAL * 2,
                )
                if resp.status_code == 200:
                    logger.debug("Scheduler pinged")
                else:
                    logger.warning("Scheduler alive returned %s", resp.status_code)
            except Exception as e:
                logger.error("Notify alive error: %s", e)
        
    async def worker_alive(self):
        while not self.stop_evt.is_set():
            await asyncio.sleep(NOTIFY_ALIVE_INTERVAL)
            await asyncio.to_thread(self._notify_alive, list(self.inflight))


    async def poll(self):
        while not self.stop_evt.is_set():
            session_timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=session_timeout) as session:
                logger.debug("Connecting to scheduler")
                try:
                    async with session.get(f"{self.scheduler_url}/next-task",
                                           params={"worker_id": self.worker_id,
                                                   "queue_name": self.queue_name}) as resp:
                        if resp.status == 200:
                            task = await resp.json()
                            logger.info("%s got new task: %s", self.worker_id, task)
                            self.inflight.add(task["run_id"])
                            await self.tasks_q.put(task)
                            logger.info("Hello")
                except Exception:
                    await asyncio.sleep(5)
                    
    async def executor(self, name):
        while not self.stop_evt.is_set():
            logger.info("Executor %s - Checking for new tasks to be executed", name)
            task = await self.tasks_q.get()
            if task is None:
                logger.debug("No tasks, idling")
                self.tasks_q.task_done()
                continue
            try:
                res = await self.loop.run_in_executor(self.process_pool, execute_task, self.sitename, task)
            except Exception as e:
                logger.error("Executor %s error: %s", name, e)
                logger.exception(e)
            finally:
                self.inflight.discard(task["run_id"])
                self.tasks_q.task_done()
              
    async def shutdown_worker(self, consumers, alive_task):
        logger.info("Worker is shutting down")
        self.stop_evt.set()
        for _ in consumers:
            await self.tasks_q.put(None)
        await asyncio.gather(*consumers, return_exceptions=True)
        alive_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await alive_task
        if self.process_pool:
            self.process_pool.shutdown(wait=True, cancel_futures=False)
        await self.say_goodbye()
        
        logger.info("Worker shutdown complete")

    async def say_goodbye(self):
        """
        Inform the scheduler queue that the workers is leaving
        """
        logger.info("Saying good by to scheduler/queue")
        session_timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=session_timeout) as session:
            try:
                async with session.get(f"{self.scheduler_url}/leave", params={"worker_id": self.worker_id}) as resp:
                    if resp.status == 200:
                        logger.info("Informed scheduler, got %s response", resp.status)
                        return True
                    logger.warning("Scheduler leave returned %s", resp.status)
            except Exception as e:
                logger.error("Unable to leave scheduler: %s", e)
        return False

    async def start(self):

        logger.info("Starting Task Worker %s for site %s - queue %s - %s procs ",
                    self.worker_id, self.sitename,
                    self.queue_name,
                    self.processes)

        self.loop = asyncio.get_running_loop()
        self.process_pool = ProcessPoolExecutor(max_workers=self.processes)

        consumers = [
            asyncio.create_task(self.executor(f"E{i}")) for i in range(self.processes)
        ]
        poller_task = asyncio.create_task(self.poll())
        alive_task = asyncio.create_task(self.worker_alive())
        
        # signals
        stop = asyncio.Event()
        
        def _signal(*_):
            stop.set()
        for sig in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
            if sig:
                with contextlib.suppress(NotImplementedError):
                    self.loop.add_signal_handler(sig, _signal)

        await stop.wait()
        await self.shutdown_worker(consumers, alive_task)
        

