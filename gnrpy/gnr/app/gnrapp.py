# -*- coding: utf-8 -*-
#--------------------------------------------------------------------------
# package       : GenroPy app - see LICENSE for details
# module gnrapp : Genro application architecture.
# Copyright (c) : 2004 - 2007 Softwell sas - Milano 
# Written by    : Giovanni Porcari, Michele Bertoldi
#                 Saverio Porcari, Francesco Porcari , Francesco Cavazzana
#--------------------------------------------------------------------------
#This library is free software; you can redistribute it and/or
#modify it under the terms of the GNU Lesser General Public
#License as published by the Free Software Foundation; either
#version 2.1 of the License, or (at your option) any later version.

#This library is distributed in the hope that it will be useful,
#but WITHOUT ANY WARRANTY; without even the implied warranty of
#MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
#Lesser General Public License for more details.

#You should have received a copy of the GNU Lesser General Public
#License along with this library; if not, write to the Free Software
#Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA


import ast
import sys
import re
import types
import importlib
import importlib.metadata
from packaging.requirements import Requirement
from packaging.version import Version
import os
import hashlib
import smtplib
import time
from datetime import datetime
import glob
import subprocess
from urllib.parse import urlparse, unquote
from collections import defaultdict
from email.mime.text import MIMEText

from gnr.core.gnrclasses import GnrClassCatalog
from gnr.core.gnrbag import Bag
from gnr.core.gnrlocale import defaultLocale
from gnr.core.gnrdecorator import extract_kwargs, deprecated
from gnr.core.gnrlang import  objectExtract,gnrImport, instanceMixin, GnrException
from gnr.core.gnrerror import tracebackBag
from gnr.core.gnrstring import makeSet, toText, splitAndStrip, like, boolean
from gnr.core.gnrsys import expandpath
from gnr.core.gnrconfig import getGnrConfig
from gnr.core import gnrlog
from gnr.utils import ssmtplib
from gnr.app.pathresolver import PathResolver
from gnr.app import logger
from gnr.app.gnrlocalization import AppLocalizer
from gnr.sql.gnrsql import GnrSqlDb
from gnr.core.gnrstructures import GnrStructData

class GnrRestrictedAccessException(GnrException):
    """GnrRestrictedAccessException"""
    code = 'GNRAPP-001'
    description = '!!User not allowed'


class GnrUndeclaredPackageException(GnrException):
    """Raised by the strict check (``gnr app checkdep --strict``) when a package
    reached through ``Package.required_packages()`` is not declared in the packages
    section of ``instanceconfig.xml``."""
    code = 'GNRAPP-002'
    description = '!!Required package not declared in instanceconfig'


class GnrPackageNotFoundException(GnrException):
    """No package folder found for a package id in the known packages roots."""
    code = 'GNRAPP-003'
    description = '!!Package not found'


class GnrUnresolvedPackageException(GnrException):
    """The package closure cannot be computed from the sources without importing
    package code (``gnr app checkdep --requirements``)."""
    code = 'GNRAPP-004'
    description = '!!Package closure not readable from the sources'


class NullLoader(object):
    """TODO"""

    def __init__(self, name, module_path, package):
        self.name = name
        self.module_path = module_path
        self.package=package

    def load_module(self,fullname):
        """TODO

        :param fullname: TODO"""
        if fullname in sys.modules:
            return sys.modules[fullname]

    def exec_module(self, module):
        #sys.modules[self.name]=module
        pass

    def create_module(self, spec):
        pkg_module=types.ModuleType(self.name)
        pkg_module.__file__ = None
        pkg_module.__name__ = self.name
        pkg_module.__path__ = None
        pkg_module.__loader__ = self
        pkg_module.__package__ = self.package
        return pkg_module

class ApplicationCache(object):
    def __init__(self,application=None):
        self.application = application
        self.cache = {}
    
    def getItem(self,key,defaultFactory=None):
        item =  self.cache.get(key,None)
        if item is None and defaultFactory:
            item = defaultFactory()
            self.setItem(key,item)
        return item

    
    def setItem(self,key,value):
        self.cache[key] = value

    def updatedItem(self,key):
        self.cache.pop(key,None)

    def discardLocalItem(self,key):
        self.cache.pop(key,None)

    def expiredItem(self,key):
        return key not in self.cache


class GnrModuleFinder:
    """TODO"""
    
    path_list=[]
    app_list=set()
    instance_lib = None
    def __init__(self, app):
        self.app = app
        if app not in self.app_list:
            self.app_list.add(app)
        if self.instance_lib is None:
            self.instance_lib = os.path.join(app.instanceFolder, 'lib')

    def __str__(self):
        return f"<{self.__class__.__name__}>"

    def find_spec(self, fullname, path, target=None):
        splitted=fullname.split('.')
        if splitted[0] != 'gnrpkg':
            return
        n_segments = len(splitted)
        if n_segments==1:
            if 'gnrpkg' in sys.modules:
                return sys.modules['gnrpkg'].__spec__
            else:
                spec = importlib.machinery.ModuleSpec('gnrpkg', NullLoader('gnrpkg', [self.instance_lib], 'gnrpkg'),is_package=True)
                spec.submodule_search_locations=None
                return spec
        elif n_segments==2:
            pkg = splitted[1]
            spec= self._get_gnrpkg_module_spec(pkg)
            return spec

    def pkg_in_app_list(self, pkg):
        for a in self.app_list:
            if pkg in a.packages:
                return a.packages[pkg]

    def _get_gnrpkg_module_spec(self, pkg):
        gnrpkg = self.pkg_in_app_list(pkg)
        if not gnrpkg:
            return
        gnrpkg_module_name= 'gnrpkg.%s'%pkg 
        spec = importlib.machinery.ModuleSpec(gnrpkg_module_name, NullLoader(gnrpkg_module_name, [self.instance_lib], 'gnrpkg'), is_package=True)
        if os.path.isdir(os.path.join(gnrpkg.customFolder,'lib')):
            spec.submodule_search_locations.append(os.path.join(gnrpkg.customFolder,'lib'))
        spec.submodule_search_locations.append(os.path.join(gnrpkg.packageFolder,'lib'))
        return spec

class GnrImportException(GnrException):
    """TODO"""
    pass

class GnrMixinObj(object):
    """TODO"""
    def __init__(self):
        pass

class DbStoresHandler(object):
    """Handler for using multi-database"""
        
    def __init__(self, db):
        self.db = db
        self.auxstores = {}
        self._dbstores_checked_at = 0
        self._provisioning_status_migrated = False
        instance_dbstores = db.application.config['dbstores'] if db.application.config else None
        if instance_dbstores:
            for n in instance_dbstores:
                self.add_auxstore(n.label,n.attr)

    @property
    def dbstores(self):
        with self.db.tempEnv(storename=False):
            # Registers are per pod, so other pods' changes need a local expiry;
            # a shared invalidation here would make every worker recompute.
            if time.monotonic() - self._dbstores_checked_at >= 5:
                self.db.application.cache.discardLocalItem('MULTI_DBSTORES')
                self._dbstores_checked_at = time.monotonic()
            return self.db.application.cache.getItem('MULTI_DBSTORES',defaultFactory=self._calculate_multidbstores)

    def _calculate_multidbstores(self):
        result = {}
        if self.db.storetable:    
            dbdict = self.get_dbdict()
            if not dbdict:
                return result
            condition = '$dbstore IN :databases'
            columns = '$dbstore'
            storetable = self.db.table(self.db.storetable)
            startup_ts = False
            if self._has_provisioning_status():
                condition += " AND ($provisioning_status IS NULL OR $provisioning_status='ready')"
                startup_ts = 'startup_data_ts' in storetable.columns
                if startup_ts:
                    columns += ',$provisioning_status,$startup_data_ts'
            # The store list is cached for the whole application: the current
            # user's partition must not filter it, and raw_fetch would not
            # supply the partition's env parameters anyway.
            query = storetable.query(
                where=condition, ignorePartition=True,
                databases=list(dbdict.keys()),columns=columns)
            # Discovery must release its read lock before schema migration on
            # another connection, without committing the caller's pending work.
            dbstores = self.db.adapter.raw_fetch(query.sqltext, query.sqlparams)
            for r in dbstores:
                storename = r['dbstore']
                result[storename] = dict(database=dbdict[storename])
                # Only a provisioned store can be told apart as never initialised:
                # older ones may lack startup_data_ts while holding their data.
                if startup_ts and r['provisioning_status'] == 'ready' and not r['startup_data_ts']:
                    result[storename]['startup_data'] = False
        return result
    
    def _has_provisioning_status(self):
        # The main schema must remain readable while upgrading older instances;
        # once migrated the column stays, so only a positive answer is cached.
        if not self._provisioning_status_migrated:
            table = self.db.table(self.db.storetable)
            self._provisioning_status_migrated = any(
                col['name'] == 'provisioning_status' for col in
                self.db.adapter.getColInfo(table.model.sqlname, table.model.sqlschema))
        return self._provisioning_status_migrated

    def get_dbdict(self):
        existing_databases = self.db.adapter.listElements('databases',manager=True)
        if self.db.dbname not in existing_databases:
            return {}
        multidb_prefix = self.db.multidb_prefix
        return {dbname[len(multidb_prefix):]:dbname for dbname in existing_databases if dbname.startswith(multidb_prefix)}
            
    def raw_multdb_dbstores(self):
        result = {}
        if self.db.storetable:    
            dbdict = self.get_dbdict()
            if not dbdict:
                return result
            pkgname,tblname = self.db.storetable.split('.')
            pkgattr = self.db.application.packages[pkgname].attributes
            sqlschema = pkgattr.get('sqlschema') or pkgname
            sqlprefix = True if pkgattr.get('sqlprefix') is not False else False
            tblname = tblname if not sqlprefix else f'{pkgname}_{tblname}'
            adaptSqlName = self.db.adapter.adaptSqlName
            sqltblfullname = f'{adaptSqlName(sqlschema)}.{adaptSqlName(tblname)}'
            dbstores = self.db.adapter.raw_fetch(f"""
                SELECT dbstore FROM {sqltblfullname} WHERE dbstore IS NOT NULL
            """)
            for r in dbstores:
                storename = r['dbstore']
                if storename in dbdict:
                    result[storename] = dict(database=dbdict[storename])
        return result


    def add_auxstore(self, storename, dbattr=None):
        """TODO
        :param storename: TODO
        :param check: TODO"""
        self.auxstores[storename] = dict(database=dbattr.get('dbname', storename),
                                        host=dbattr.get('host', self.db.host), user=dbattr.get('user', self.db.user),
                                        password=dbattr.get('password', self.db.password),
                                        port=dbattr.get('port', self.db.port),
                                        implementation=dbattr.get('implementation'),
                                        dbbranch=dbattr.get('dbbranch'),
                                        remote_host=dbattr.get('remote_host'),
                                        remote_port=dbattr.get('remote_port'))
        return dbattr

    def dbstore_check(self, storename, verbose=False):
        """checks if dbstore exists and if it needs to be aligned
        
        :param storename: TODO
        :param verbose: TODO"""
        with self.db.tempEnv(storename=storename):
            self.db.use_store(storename)
            changes = self.db.model.check()
            if changes and not verbose:
                return False
            elif changes and verbose:
                return changes
            else: #not changes
                return True
            
    def create_dbstore(self,storename):
        self.db.createDb(f'{self.db.multidb_prefix}{storename}')
        self.refresh_dbstores()

    @deprecated(message='Storetable-based architecture auto-detects stores. Use create_dbstore instead.')
    def add_dbstore_config(self, storename, dbname=None, host=None,  # noqa: ARG002
                           user=None, password=None, port=None,
                           save=None, **_kwargs):
        """Deprecated: creates dbstore without XML config file.

        Storetable-based architecture auto-detects stores from database.
        This method now delegates to create_dbstore for backward compatibility.

        Args dbname, host, user, password, port are kept for API compatibility but ignored.
        """
        del dbname, host, user, password, port  # unused, kept for API compatibility
        self.create_dbstore(storename)
        if save:
            self.dbstore_align(storename)

    @deprecated(message='Storetable-based architecture auto-detects stores. This method has no effect.')
    def drop_dbstore_config(self, _storename):
        """Deprecated: no-op in storetable-based architecture.

        Storetable-based architecture auto-detects stores from database.
        Store removal should be handled by deleting the storetable record.
        """
        pass

    def refresh_dbstores(self):
        self.db.application.cache.updatedItem('MULTI_DBSTORES')


    def dbstore_align(self, storename, changes=None):
        """TODO
        
        :param storename: TODO
        :param changes: TODO. """

        # current_language is set to None in the migration context like this
        # in order to properly handle all the localized columns in the models
        with self.db.tempEnv(storename=storename, current_language=None):
            self.db.syncOrmToSql()

class GnrSqlAppDb(GnrSqlDb):
    """TODO"""
    def __init__(self, *args, **kwargs):
        if not kwargs.get("application", None):
            raise TypeError("'application' is mandatory for GnrSqlAppDb")
        
        super().__init__(*args, **kwargs)
        
    @property
    def stores_handler(self):
        handler = getattr(self, '_stores_handler', None)
        if handler is None:
            handler = DbStoresHandler(self)
            self._stores_handler = handler
        return handler

    @property
    def debug(self):
        """TODO"""
        return self.application.debug
        
    @property
    def dbstores(self):
        return self.stores_handler.dbstores
        
    @property
    def auxstores(self):
        return self.stores_handler.auxstores
    
    @property
    def tenant_table(self):
        tenant_table = None
        for pkgNode in self.application.config['packages']:
            tenant_table = pkgNode.attr.get('tenant_table') or tenant_table
        return tenant_table
    
    @property
    def multidb_config(self):
        result = getattr(self, '_multidb_config', None)
        if result is None:
            result = {}
            for n in self.application.config['packages']:
                if n.attr.get('storetable'):
                    result.update(n.attr)
            self._multidb_config = result
        return result
    
    def registerMacros(self):
        """Register SQL macros: base + adapter + app-level + package-level.

        Registration order:
            1. Base macros (IN_RANGE, PERIOD) via super()
            2. Adapter macros (TSQUERY, TSRANK, etc.) via super()
            3. App-level macros (PREF, THIS, BAG, BAGCOLS) — here
            4. Package macros via pkgBroadcast

        Passes ``self`` (the db) to pkgBroadcast so packages can call
        ``db.addMacro()`` even though ``application.db`` is not yet
        assigned at this point in the init sequence.
        """
        super().registerMacros()
        from gnr.sql.gnrsqldata.compiler import (
            PREFFINDER, THISFINDER,
            BAGEXPFINDER, BAGCOLSEXPFINDER
        )
        self.addMacro('PREF', PREFFINDER, None)
        self.addMacro('THIS', THISFINDER, None)
        self.addMacro('BAG', BAGEXPFINDER, None)
        self.addMacro('BAGCOLS', BAGCOLSEXPFINDER, None)
        if self.application:
            self.application.pkgBroadcast('registerMacros', self)

    def checkTransactionWritable(self, tblobj):
        """TODO
        
        :param tblobj: the :ref:`database table <table>` object"""
        if self.currentEnv.get('forced_transaction'):
            return
        if not hasattr(tblobj, '_usesTransaction'):
            tblobj._usesTransaction = boolean(
                    tblobj.attributes.get('transaction', tblobj.pkg.attributes.get('transaction', '')))
        if not self.inTransactionDaemon and tblobj._usesTransaction:
            raise GnrWriteInReservedTableError('%s.%s' % (tblobj.pkg.name, tblobj.name))
        

    @property
    def storetable(self):
        return self.multidb_config.get("storetable")

    @property
    def localizer(self):
        return self.application.localizer


    def notifyDbUpdate(self,tblobj,recordOrPkey=None,**kwargs):
        self.application.notifyDbUpdate(tblobj,recordOrPkey=recordOrPkey,**kwargs)
    
        
    def delete(self, tblobj, record, **kwargs):
        """Delete a record in the database
        
        :param tblobj: the :ref:`database table <table>` object
        :param record: the record to be deleted"""
        self.checkTransactionWritable(tblobj)
        GnrSqlDb.delete(self, tblobj, record,**kwargs)
        if self.systemDbEvent():
            return
        self.application.notifyDbEvent(tblobj, record, 'D')
        
    def update(self, tblobj, record, old_record=None, pkey=None,**kwargs):
        """Update a record in the database
        
        :param tblobj: the :ref:`database table <table>` object
        :param record: the new record
        :param old_record: the old record to be updated
        :param pkey: the record :ref:`primary key <pkey>`"""
        self.checkTransactionWritable(tblobj)
        GnrSqlDb.update(self, tblobj, record, old_record=old_record, pkey=pkey,**kwargs)
        if self.systemDbEvent():
            return
        self.application.notifyDbEvent(tblobj, record, 'U', old_record)
        
    def insert(self, tblobj, record, **kwargs):
        """Insert a record in the database

        :param tblobj: the :ref:`database table <table>` object
        :param record: the record to be inserted"""
        self.checkTransactionWritable(tblobj)
        GnrSqlDb.insert(self, tblobj, record,**kwargs)
        if self.systemDbEvent():
            return
        self.application.notifyDbEvent(tblobj, record, 'I')
       

    def raw_delete(self, tblobj, record, **kwargs):

        """Delete a record in the database
        
        :param tblobj: the :ref:`database table <table>` object
        :param record: the record to be deleted"""
        self.checkTransactionWritable(tblobj)
        GnrSqlDb.raw_delete(self, tblobj, record,**kwargs)
        if self.systemDbEvent():
            return
        self.application.notifyDbEvent(tblobj, record, 'D')
        
    def raw_update(self, tblobj, record, old_record=None,pkey=None,**kwargs):
        """Update a record in the database
        
        :param tblobj: the :ref:`database table <table>` object
        :param record: the new record
        :param old_record: the old record to be updated
        :param pkey: the record :ref:`primary key <pkey>`"""
        self.checkTransactionWritable(tblobj)
        GnrSqlDb.raw_update(self, tblobj, record,old_record=old_record, pkey=pkey,**kwargs)
        if self.systemDbEvent():
            return
        old_record = record or dict(record)
        self.application.notifyDbEvent(tblobj, record, 'U', old_record)
        
    def raw_insert(self, tblobj, record, **kwargs):
        """Insert a record in the database

        :param tblobj: the :ref:`database table <table>` object
        :param record: the record to be inserted"""
        self.checkTransactionWritable(tblobj)
        GnrSqlDb.raw_insert(self, tblobj, record,**kwargs)
        if self.systemDbEvent():
            return
        self.application.notifyDbEvent(tblobj, record, 'I')

    def getResource(self, tblobj, path):
        """TODO

        :param tblobj: the :ref:`database table <table>` object
        :param path: TODO"""
        app = self.application
        resource = app.site.loadResource(tblobj.pkg.name, 'tables', tblobj.name, path)
        resource.site = app.site
        resource.table = tblobj
        resource.db = self
        return resource
    
    def onDbCommitted(self):
        """TODO"""
        self.application.onDbCommitted()
        
    def getFromStore(self, path, dflt):
        """TODO
        
        :param path: TODO
        :param dflt: TODO"""
        return self.currentPage.pageStore().getItem(path,dflt)
        
    @property
    def currentPage(self):
        return self.application.site.currentPage if hasattr(self.application,'site') else None

    def quickThermo(self,iterable,*args,**kwargs):
        if not self.currentPage:
            return iterable
        return self.currentPage.utils.quickThermo(iterable,*args,**kwargs)

    def thermoMessage(self,*args,**kwargs):
        if not self.currentPage:
            return
        return self.currentPage.utils.thermoMessage(*args,**kwargs)


    @property
    def currentUser(self):
        return self.currentEnv.get('user') or (self.currentPage and self.currentPage.user)

    def localVirtualColumns(self,table):
        page = self.currentPage
        if not page:
            return
        maintable = getattr(page,'maintable',None)
        result = Bag()
        fmethods = [v for v in [getattr(page,k) for k in dir(page) if k.startswith('formulacolumn_')]]
        for f in fmethods:
            fckw = dict(f.formulaColumn_kw)
            ftable = fckw.get('table',maintable)
            if ftable == table:
                r = f()
                if isinstance(r,dict):
                    r = [r]
                if isinstance(r,list):
                    for c in r:
                        kw = dict(fckw)
                        kw.update(c)
                        result.setItem(kw.pop('name'),None,**kw)
                else:
                    fckw['sql_formula'] = r
                    result.setItem(fckw.pop('name'),None,**fckw)
        return result

    def customVirtualColumns(self,table):
        if self.package('adm') and table!='adm.userobject':
            userobject = self.table('adm.userobject')
            pkg,tbl = table.split('.')
            f = userobject.query(where='$tbl=:t AND objtype=:fc',t=table,fc='formulacolumn',bagFields=True).fetch()
            result = Bag()

            for r in f:
                b = Bag(r['data'])
                kw = b.asDict(ascii=True)
                kw['name_long'] = r['description']
                result.setItem(b.pop('fieldname'),None,**kw)
            return result

    def _getUserConfiguration(self,table=None,user=None,user_group=None):
        if self.package('adm'):
            return self.table('adm.user_config').getInfoBag(tbl=table,user=user,
                                                        user_group=user_group)



class GnrPackagePlugin(object):
    """TODO"""
    def __init__(self, pkg, path):
        self.pkg = pkg
        self.application = self.pkg.application
        plugin_id = os.path.basename(path)
        self.id = plugin_id
        self.path = path
        self.pluginFolder=path
        model_path = os.path.join(self.pluginFolder,'model')
        self.model_path = model_path if os.path.isdir(model_path) else ''
        resources_path = os.path.join(self.pluginFolder,'resources')
        self.resources_path = resources_path if os.path.isdir(resources_path) else ''
        webpages_path = os.path.join(self.pluginFolder,'webpages')
        self.webpages_path = webpages_path if os.path.isdir(webpages_path) else ''
        config_path = os.path.join(self.pluginFolder,'config.xml')
        self.config = Bag(config_path) if os.path.isfile(config_path) else Bag()
        self.application.config['package_plugins.%s.%s'%(pkg.id,self.id)]=self.config
        
class GnrPackage(object):
    """TODO"""
    def __init__(self, pkg_id, application,
                 path=None, filename=None, project=None, **pkgattrs):
        self.id = pkg_id
        filename = filename or pkg_id
        self.application = application

        # FIXME: os.path.join won't accept None as a value
        # for path, which is the default value of the method
        # parameter, and no checks are being made on it.
        self.packageFolder = os.path.join(path, filename)
        self.libPath = os.path.join(self.packageFolder, 'lib')
        sys.path.append(self.libPath)
        self.attributes = {}
        self.tableMixins = {}
        self.plugins = {}
        self.loadPlugins()
        self.projectInfo = None

        # TODO: verify that this 'info.xml' loading is really needed,
        # couldn't find any trace of usage around.
        if not project:
            projectPath = os.path.normpath(os.path.join(self.packageFolder,'..','..'))
            projectInfoPath = os.path.join(projectPath,'info.xml')
            project = os.path.split(projectPath)[1]
            if os.path.exists(projectInfoPath):
                self.projectInfo = Bag(projectInfoPath)

                
        if not self.projectInfo:
            self.projectInfo = Bag(('project',None,dict(name=project,code=project,language='en')))
            
        self.project = project 
        self.customFolder = os.path.join(self.application.instanceFolder, 'custom', pkg_id)
        try:
            self.main_module = gnrImport(os.path.join(self.packageFolder, 'main.py'),avoidDup=True)
        except Exception as e:
            logger.exception(e)
            raise GnrImportException(
                    "Cannot import package %s from %s: %s" % (pkg_id, os.path.join(self.packageFolder, 'main.py'), str(e)))
        self.pkgMixin = GnrMixinObj()
        self._mixinPackageClass(getattr(self.main_module, 'Package', None))
        
        self.baseTableMixinCls = getattr(self.main_module, 'Table', None)
        self.baseTableMixinClsCustom = None
        
        self.webPageMixin = getattr(self.main_module, 'WebPage', None)
        self.webPageMixinCustom = None
        
        self.attributes.update(self.pkgMixin.config_attributes())
        custom_mixin = os.path.join(self.customFolder, 'custom.py')
        self.custom_module = None
        if os.path.isfile(custom_mixin):
            self.custom_module = gnrImport(custom_mixin,avoidDup=True, silent=False)
            self._mixinPackageClass(getattr(self.custom_module, 'Package', None))
        
            self.attributes.update(self.pkgMixin.config_attributes())
            self.webPageMixinCustom = getattr(self.custom_module, 'WebPage', None)
            self.baseTableMixinClsCustom = getattr(self.custom_module, 'Table', None)
        
        instanceMixin(self, self.pkgMixin)
        self.attributes.update(pkgattrs)
        self.disabled = boolean(self.attributes.get('disabled'))

    def _mixinPackageClass(self, source):
        instanceMixin(self.pkgMixin, source)
        declared = getattr(source, 'required_packages', None)
        if declared is not None and not callable(declared):
            # instanceMixin copies callables only: the attribute form becomes a method
            self.pkgMixin.required_packages = types.MethodType(
                    lambda obj, required=tuple(declared): list(required), self.pkgMixin)

    def initTableMixinDict(self):
        self.tableMixinDict = {}
        modelFolder = os.path.join(self.packageFolder, 'model')
        self.loadTableMixinDict(self.main_module, modelFolder)
        for pkgid, apppkg in list(self.application.packages.items()):
            externalPkgModelFolder = os.path.join(apppkg.packageFolder,'model','_packages',self.id)
            self.loadTableMixinDict(self.main_module, externalPkgModelFolder, fromPkg=pkgid)
        for plugin in self.getPlugins():
            pluginModelFolder = os.path.join(plugin.path, 'model')
            self.loadTableMixinDict(self.main_module, pluginModelFolder, pluginId=plugin.id)
        if os.path.isdir(self.customFolder):
            customModelFolder = os.path.join(self.customFolder, 'model')
            self.loadTableMixinDict(self.custom_module, customModelFolder, model_prefix='custom_')
        self.configure()

    @property
    def language(self):
        return self.attributes.get('language') or self.projectInfo['project?language']

    @property
    def db(self):
        return self.application.db
    
    def required_packages(self):
        return []
    
    def loadPlugins(self):
        """TODO"""
        plugin_folders=glob.glob(os.path.join(self.application.pluginFolder,self.id,'*'))
        for plugin_folder in plugin_folders:
            plugin = GnrPackagePlugin(self, plugin_folder)
            self.plugins[plugin.id] = plugin
        
    def getPlugins(self):
        """TODO"""
        return list(self.plugins.values())
    
    def loadTableMixinDict(self, module, modelfolder, model_prefix='', pluginId=None, fromPkg=None):
        """TODO
        
        :param module: TODO
        :param modelfolder: TODO
        :param model_prefix: TODO"""
        tbldict = {}
        if module:
            tbldict = dict([(x[6:], getattr(module, x)) for x in dir(module) if x.startswith('Table_')])
        #modelfolder=os.path.join(folder,'model')
        
        if os.path.isdir(modelfolder):
            tbldict.update(dict([(x[:-3], None) for x in os.listdir(modelfolder)
                                 if x.endswith('.py') and x != '__init__.py']))
        tblkeys = list(tbldict.keys())
        tblkeys.sort()
        for tbl in tblkeys:
            cls = tbldict[tbl]
            if not tbl in self.tableMixinDict:
                self.tableMixinDict[tbl] = GnrMixinObj()
                instanceMixin(self.tableMixinDict[tbl], self.baseTableMixinCls)
                instanceMixin(self.tableMixinDict[tbl], self.baseTableMixinClsCustom)
            if not cls:
                tbl_module = gnrImport(os.path.join(modelfolder, '%s.py' % tbl),
                                       avoidDup=True, silent=False)
                tbl_cls = getattr(tbl_module, 'Table', None)
                if not fromPkg:
                    instanceMixin(self.tableMixinDict[tbl], tbl_cls)
                else:
                    special_methods = ['config_db','trigger_onInserting','trigger_onInserted','trigger_onUpdating',
                                        'trigger_onUpdated','trigger_onDeleting','trigger_onDeleted']
                    special_methods = ','.join(special_methods)
                    instanceMixin(self.tableMixinDict[tbl], tbl_cls, methods=special_methods, suffix='%s'%fromPkg)
                    instanceMixin(self.tableMixinDict[tbl], tbl_cls, exclude=special_methods)
                
                self.tableMixinDict[tbl]._plugins = dict()
                #self.tableMixinDict[tbl]._filename = tbl
                # mbertoldi commented out the following two lines as they are useless
                #for cname in dir(tbl_module):
                #    member = getattr(tbl_module, cname, None)
            else:
                if not fromPkg:
                    instanceMixin(self.tableMixinDict[tbl], cls)
            if pluginId:
                setattr(self.tableMixinDict[tbl],'_pluginId',pluginId)
                
    def config_attributes(self):
        """Return an empty dict. You can fill it with the following keys:
        
        * ``sqlschema`` includes a string with the name of the database schema.
        
          .. note:: we suggest you to call with the same name both the schema and the
                    package. For more information, check the
                    :ref:`introduction to a package <packages_introduction>`.
                    
        * ``comment`` includes a comment string.
        * ``name_short`` includes a string of the :ref:`name_short` of the schema.
        * ``name_long`` includes a string of the :ref:`name_long` of the schema.
        * ``name_plural`` includes a string of the :ref:`name_plural` of the schema.
        
        If you follow the instructions of the :ref:`project_autocreation` documentation section,
        you will find your :ref:`packages_main` file with the ``config_attributes`` method filled
        as the following one::
        
            def config_attributes(self):
                return dict(comment='packageName',sqlschema='packageName',
                            name_short='packageName', name_long='packageName', name_full='packageName')
                            
        where ``packageName`` is the name of your package (as you can see, by default your schema will
        be called with the same name of your package)"""
        return {}
        
    def onAuthentication(self, avatar):
        """Hook after authentication: receive the avatar and can add information to it
        
        :param avatar: the avatar (user that logs in)"""
        pass
        
    def configure(self):
        """Build db structure in this order:
        
        * package config_db.xml
        * custom package config_db.xml
        * customized Table objects (method config_db)
        * customized Table objects (method config_db_custom)
        * customized Package objects (method config_db)
        * customized Package objects (method config_db_custom)
        """
        struct = self.application.db.model.src
        struct.package(self.id, **self.attributes)
        
        config_db_xml = os.path.join(self.packageFolder, 'model', 'config_db.xml')
        
        if os.path.isfile(config_db_xml):
            struct.update(config_db_xml)
        
        config_db_xml = os.path.join(self.customFolder, 'model', 'config_db.xml')
        if os.path.isfile(config_db_xml):
            struct.update(config_db_xml)
        
    def onApplicationInited(self):
        """TODO"""
        pass  

    def envPreferences(self):
        "key:preference path, value:path inside dbenv"
        return {}        
    
    def onDbSetup(self):
        self.tableBroadcast('onDbSetup,onDbSetup_*')

    def onDbUpgrade(self):
        self.tableBroadcast('onDbUpgrade,onDbUpgrade_*')

    def onDbUpgradeDone(self):
        self.tableBroadcast('onDbUpgradeDone,onDbUpgradeDone_*')

    def tableBroadcast(self,evt,autocommit=False,**kwargs):
        changed = False
        for evt in evt.split(','):
            changed = changed or self._tableBroadcast(evt,**kwargs)
        return changed
    
    def _tableBroadcast(self,evt,autocommit=False,**kwargs):
        changed = False
        db = self.application.db
        for tname,tblobj in list(db.packages[self.id].tables.items()):
            if evt.endswith('*'):
                handlers = list(objectExtract(tblobj.dbtable,evt[:-1]).values())
            else:
                handlers = [getattr(tblobj.dbtable,evt,None)]

            handler = getattr(tblobj.dbtable,evt,None)
            for handler in [_f for _f in handlers if _f]:
                result = handler(**kwargs)
                changed = changed or result
        if changed and autocommit:
            db.commit()
        return changed


class GnrApp(object):
    """Opens a GenroPy application :ref:`instance <instances>`
    
    :param instanceFolder: instance folder or name
    :param custom_config:  a :ref:`bag` or dictionary that will override configuration value
    :param db_attrs:    a dict of db connection attributes that override
                        the ones read from instanceconfig.
    
    If you want to interact with a Genro instance from your own python script, you can use this class directly.
    
    Example:
    
    >>> testgarden = GnrApp('testgarden')
    >>> testgarden.db.table('showcase.person').query().count()
    12"""
    def __init__(self, instanceFolder=None, custom_config=None,
                 debug=False, restorepath=None,
                 enabled_packages=None, db_attrs=None, config_only=False, **kwargs):
        self.aux_instances = {}
        self.config_only = config_only
        self.gnr_config = getGnrConfig(set_environment=not config_only)
        self.path_resolver = PathResolver(gnr_config=self.gnr_config)
        self.debug=debug
        self.remote_db = None
        self.instanceFolder = ''
        self.instanceName = ''
        self.project_packages_path = None
        self.enabled_packages = enabled_packages
        if instanceFolder:
            if ":" in instanceFolder:
                if sys.platform == 'win32':
                    if instanceFolder.count(':') > 1:
                        _s = instanceFolder.split(":")
                        instanceFolder = ":".join(_s[:2])
                        self.remote_db = _s[-1]
                else:
                    instanceFolder,self.remote_db  = instanceFolder.split(':',1)
            self.instanceFolder = self.instance_name_to_path(instanceFolder)
            self.instanceName = os.path.basename(self.instanceFolder)
            project_packages_path = os.path.normpath(os.path.join(self.instanceFolder, '..', '..', 'packages'))
            if os.path.isdir(project_packages_path):
                self.project_packages_path = project_packages_path
            if os.path.exists(os.path.join(self.instanceFolder,'config','instanceconfig.xml')):
                self.instanceFolder = os.path.join(self.instanceFolder,'config')

            if not config_only:
                self.load_logging_conf()

        if not config_only:
            sys.meta_path.insert(0,self.get_modulefinder())
        self.pluginFolder = os.path.normpath(os.path.join(self.instanceFolder, 'plugin'))
        self.kwargs = kwargs
        self.packages = Bag()
        self.packagesIdByPath = {}
        self._declared_packages = None
        self._package_closure = None
        self.config = self.load_instance_config()
        self.build_package_path()
        if self.enabled_packages:
            self.restrict_to_enabled_packages()
        if config_only:
            return
        self.config_locale = self.config('default?server_locale')
        if self.config_locale :
            os.environ['GNR_LOCALE'] = self.config_locale
        self.cache = ApplicationCache(self)
        db_settings_path = os.path.join(self.instanceFolder, 'dbsettings.xml')
        if os.path.isfile(db_settings_path):
            db_credential = Bag(db_settings_path)
            self.config.update(db_credential)
        if custom_config:
            self.config.update(custom_config)
        if self.remote_db:
            remote_db_node = self.config.getNode(f'remote_db.{self.remote_db}')
            if remote_db_node:
                remotedbattr = remote_db_node.attr
                if remotedbattr:
                    db_node = self.config.getNode('db')
                    if 'ssh_host' in remotedbattr:
                        sshattr = dict(db_node.attr)
                        sshattr.update(remotedbattr)
                        sshattr['forwarded_port'] = sshattr.pop('port',None)
                        db_node.attr['port'] = self.gnrdaemon.sshtunnel_port(**sshattr)
        if 'menu' not in self.config:
            self.config['menu'] = Bag()
            #------ application instance customization-------
        self.customFolder = os.path.join(self.instanceFolder, 'custom')
        self.dataFolder = os.path.join(self.instanceFolder, 'data')
        self.webPageCustom = None
        if os.path.isfile(os.path.join(self.customFolder, 'custom.py')):
            self.main_module = gnrImport(os.path.join(self.customFolder, 'custom.py'),avoidDup=True, silent=False)
            instanceMixin(self, getattr(self.main_module, 'Application', None))
            self.webPageCustom = getattr(self.main_module, 'WebPage', None)
        self.init(restorepath=restorepath, db_attrs=db_attrs)
        self.creationTime = time.time()

    def get_modulefinder(self):
        """TODO"""
        return GnrModuleFinder(self)

    def save_logging_conf(self, conf_bag, apply=False):
        logger.debug("Saving new logging configuration")
        log_conf = os.path.join(self.instanceFolder, "logging.xml")
        with open(log_conf, "w") as wfp:
            wfp.write(conf_bag.toXml())
        if apply:
            gnrlog.apply_dynamic_conf(conf_bag)
    
    def load_logging_conf(self):
        logger.debug("Loading logging configuration")
        log_conf = os.path.join(self.instanceFolder, "logging.xml")
        if os.path.isfile(log_conf):
            try:
                c = Bag(log_conf)
                gnrlog.apply_dynamic_conf(c)
                logger.debug("Logging configuration loaded")
            except:
                logger.exception("Logging configuration error")
                
    def load_instance_config(self):
        """TODO"""
        if not self.instanceFolder:
            return Bag()

        def normalizePackages(config):
            if config['packages']:
                packages = Bag()
                for n in config['packages']:
                    packages.setItem(n.attr.get('pkgcode') or n.label, n.value, n.attr)
                config['packages']  = packages
            return config
        
        instance_config_path = os.path.join(self.instanceFolder, 'instanceconfig.xml')
        base_instance_config = normalizePackages(Bag(instance_config_path, _template_kwargs=os.environ))
        instance_config = normalizePackages(self.gnr_config['gnr.instanceconfig.default_xml']) or Bag()
        template = base_instance_config['instance?template']
        if template:
            template_update = self.gnr_config['gnr.instanceconfig.%s_xml' % template]
            if template_update:
                instance_config.update(normalizePackages(template_update) or Bag())
            else:
                template_config_path = os.path.join(self.instance_name_to_path(template),'config','instanceconfig.xml')
                if os.path.exists(template_config_path):
                    instance_config.update(normalizePackages(Bag(template_config_path)) or Bag())

        if 'instances' in self.gnr_config['gnr.environment_xml']:
            for path, instance_template in self.gnr_config.digest(
                    'gnr.environment_xml.instances:#a.path,#a.instance_template') or []:
                if path == os.path.dirname(self.instanceFolder):
                    instance_config.update(normalizePackages(self.gnr_config['gnr.instanceconfig.%s_xml' % instance_template]) or Bag())
        instance_config.update(base_instance_config, preservePattern=re.compile(r'^[\$\{]'))
        return instance_config

    def dsn_to_config(self, dsn: str) -> dict:
        parsed = urlparse(dsn)
        return {
            'implementation': parsed.scheme,
            'host': parsed.hostname,
            'port': str(parsed.port),
            'user': unquote(parsed.username) if parsed.username else None,
            'password': unquote(parsed.password) if parsed.password else None,
            'dbname': parsed.path.lstrip('/'),
        }
    
    def experimentalValue(self, group, name, default=None):
        """A setting from the ``<experimental>`` tag of instanceconfig.xml.

        ``<experimental><page remoteForm="delayed"/></experimental>`` is read
        as ``experimentalValue('page', 'remoteForm')``; a missing tag is ``default``.
        """
        value = self.config['experimental.%s?%s' % (group, name)]
        return default if value is None else value

    def experimentalFlag(self, group, name, default=False):
        """A boolean switch from the ``<experimental>`` tag: a missing tag is ``default``.

        A feature on by default is switched off with an explicit ``"False"``.
        """
        return boolean(self.experimentalValue(group, name, default=default))

    def init(self, db_attrs=None, restorepath=None):
        """Initiate a :class:`GnrApp`

        :param db_attrs:    a dict of db connection attributes that override
                            the ones read from instanceconfig.
        """
        self.onIniting()
        self.base_lang = self.config['i18n?base_lang'] or 'en'
        self.catalog = GnrClassCatalog()
        self.localization = {}


        # check for packages python dependencies
        self.check_package_dependencies()
        if 'checkdepcli' in self.kwargs:
            return

        # load the packages
        for pkgid,pkgattrs,pkgcontent in self.config['packages'].digest('#k,#a,#v'):
            self.addPackage(pkgid,pkgattrs=pkgattrs,pkgcontent=pkgcontent)

        dbattrs = dict(self.config.getAttr('db') or {})
        dbattrs['implementation'] = dbattrs.get('implementation') or 'sqlite'

        if db_attrs:
            dbattrs.update(db_attrs)
        elif dbattrs.get('dbname') == '_dummydb':
            pass
        elif self.remote_db:
            rdb = self.config.get("remote_db")
            if rdb:
                rconf = rdb.getAttr(self.remote_db)
                if rconf:
                    logger.info("Using remote db: %s", self.remote_db)
                    dbattrs.update(rconf)
                else:
                    logger.error("Remote db %s does not exists", self.remote_db)
        elif dbattrs and dbattrs.get('implementation') == 'sqlite':
            dbname = dbattrs.pop('filename',None) or dbattrs['dbname']
            if not os.path.isabs(dbname):
                dbname = self.realPath(os.path.join('..','data',dbname))
            dbattrs['dbname'] = dbname

        dbattrs['application'] = self
        
        # GNR_DB_DSN env var contains a DSN, and it can be
        # used to override any configuration at runtime.
        # use case: temporary database tunnel, to run an app
        # locally by using a remote database of choice.
        if gnr_db_dsn := os.environ.get("GNR_DB_DSN", None):
            dbattrs.update(self.dsn_to_config(gnr_db_dsn))

        self.db = GnrSqlAppDb(debugger=getattr(self, 'sqlDebugger', None), **dbattrs)

        for pkgid, apppkg in list(self.packages.items()):
            apppkg.initTableMixinDict()
            self.db.packageMixin('%s' % (pkgid), apppkg.pkgMixin)
            for tblname, mixobj in list(apppkg.tableMixinDict.items()):
                self.db.tableMixin('%s.%s' % (pkgid, tblname), mixobj)
        self.db.inTransactionDaemon = False
        self.pkgBroadcast('onDbStarting')
        self.db.startup(restorepath=restorepath)
        if len(self.config['menu']) == 1:
            self.config['menu'] = self.config['menu']['#0']
        #if self.instanceMenu:
        #    self.config['menu']=self.instanceMenu

        self.localizer = AppLocalizer(self)
        self.onInited()

    @property
    def declared_packages(self):
        """The package ids declared in the packages section of ``instanceconfig.xml``,
        without their project prefix."""
        if self._declared_packages is None:
            self._declared_packages = set(k.split(':')[-1]
                                          for k in self.config['packages'].digest('#k'))
        return self._declared_packages

    def _required_packages_from_source(self, source_path):
        """Read ``required_packages`` from the ``Package`` class of *source_path* without
        importing it: in a clean environment the module may not import precisely because
        its dependencies are the ones still to install.

        Return ``(packages, None)`` for a literal list of strings, declared as a class
        attribute or as the single ``return`` of the method; ``(None, None)`` when the
        class, or the module, declares nothing and inherits only from ``gnr`` bases;
        ``(None, reason)`` when the declaration cannot be read from the source."""
        filename = os.path.basename(source_path)
        try:
            with open(source_path, encoding='utf-8') as fp:
                tree = ast.parse(fp.read())
        except (OSError, SyntaxError, ValueError) as e:
            return None, 'cannot read %s: %s' % (filename, e)
        gnr_names = set(['object'])
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and not node.level and node.module \
                    and node.module.split('.')[0] == 'gnr':
                gnr_names.update(alias.asname or alias.name for alias in node.names)
            elif isinstance(node, ast.Import):
                gnr_names.update(alias.asname or alias.name.split('.')[0] for alias in node.names
                                 if alias.name.split('.')[0] == 'gnr')
        classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Package']
        if not classes:
            return None, None
        package = classes[-1]
        attributes = [node.value for node in package.body
                      if (isinstance(node, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == 'required_packages'
                                  for t in node.targets))
                      or (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
                          and node.target.id == 'required_packages')]
        methods = [node for node in package.body
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and node.name == 'required_packages']
        if len(attributes) + len(methods) > 1:
            return None, 'required_packages is declared more than once in %s' % filename
        if attributes:
            value = attributes[0]
        elif methods:
            returns = [node for node in ast.walk(methods[0]) if isinstance(node, ast.Return)]
            if len(returns) != 1:
                return None, 'required_packages() in %s has %s return statements' % (filename, len(returns))
            value = returns[0].value
        else:
            for base in package.bases:
                root = base
                while isinstance(root, ast.Attribute):
                    root = root.value
                if not (isinstance(root, ast.Name) and root.id in gnr_names):
                    return None, 'Package in %s inherits from %s, not readable here' % (
                            filename, ast.unparse(base))
            return None, None
        if isinstance(value, (ast.List, ast.Tuple)) and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in value.elts):
            return [e.value for e in value.elts], None
        return None, 'required_packages in %s is not a literal list of strings' % filename

    def _required_packages_of(self, entry):
        """``custom.py`` is read after ``main.py``, the order ``GnrPackage`` mixes them."""
        required, reason = self._required_packages_from_source(os.path.join(entry['folder'], 'main.py'))
        custom_path = os.path.join(self.instanceFolder, 'custom', entry['pkgid'], 'custom.py')
        if not reason and os.path.isfile(custom_path):
            custom_required, reason = self._required_packages_from_source(custom_path)
            if custom_required is not None:
                required = custom_required
        if not reason:
            return required or []
        if self.kwargs.get('static_closure'):
            entry['unresolved'] = reason
            return []
        try:
            apppkg = GnrPackage(entry['pkgid'], self, path=entry['path'],
                                filename=entry['filename'], project=entry['project'])
        except GnrImportException:
            logger.warning("Cannot resolve the required packages of %s: main.py does not import"
                           " and required_packages() does not return a literal list", entry['code'])
            return []
        return apppkg.required_packages()

    def package_closure(self):
        """Every package the instance loads, keyed by package id: the ones declared in
        the packages section of ``instanceconfig.xml`` and the ones reached through
        ``Package.required_packages()``, each with the packages that require it."""
        if self._package_closure is None:
            closure = {}
            todo = [(code, dict(attrs or {}), None)
                    for code, attrs in (self.config['packages'] or Bag()).digest('#k,#a')]
            while todo:
                code, attrs, required_by = todo.pop(0)
                project, pkgid = code.split(':') if ':' in code else (None, code)
                entry = closure.get(pkgid)
                if entry:
                    if required_by:
                        entry['required_by'].add(required_by)
                    continue
                filename = attrs.get('filename') or pkgid
                entry = dict(code=code, pkgid=pkgid, project=project, path=None, filename=filename,
                             folder=None, declared=pkgid in self.declared_packages,
                             required_by=set([required_by]) if required_by else set())
                closure[pkgid] = entry
                try:
                    entry['path'] = self.pkg_path_from_attrs(pkgid, attrs, project=project)
                except GnrPackageNotFoundException:
                    if not self.kwargs.get('static_closure'):
                        raise
                    entry['unresolved'] = 'package folder not found in the packages roots'
                    continue
                entry['folder'] = os.path.join(entry['path'], filename)
                for reqcode in self._required_packages_of(entry):
                    todo.append((reqcode, {}, pkgid))
            self._package_closure = closure
        return self._package_closure

    def restrict_to_enabled_packages(self):
        """Keep in the packages section only the ``enabled_packages`` of the closure,
        the declared ones with their attributes: a process loading part of the instance
        gets a package also when it is reached through ``required_packages()`` only."""
        enabled = set(code.split(':')[-1] for code in self.enabled_packages)
        declared = self.config['packages'] or Bag()
        packages = Bag()
        for entry in self.package_closure().values():
            if entry['pkgid'] in enabled:
                node = declared.getNode(entry['code'])
                packages.setItem(entry['code'], node.value if node else None,
                                 dict(node.attr) if node else None)
        self.config['packages'] = packages
        self._declared_packages = None
        self._package_closure = None

    def has_primary_sys_package(self):
        """``gnrcore:sys`` is in the closure, declared or required, and is not declared
        ``secondary``: the instance runs the task scheduler and the task workers."""
        entry = self.package_closure().get('sys')
        if not entry or not entry['path']:
            return False
        attrs = self.config['packages'].getAttr(entry['code']) or {}
        return not attrs.get('secondary')

    @property
    def undeclared_packages(self):
        """The closure entries loaded through ``required_packages()`` only, sorted by code."""
        return sorted((e for e in self.package_closure().values() if not e['declared']),
                      key=lambda e: e['code'])

    @property
    def unresolved_packages(self):
        """The closure entries whose folder or ``required_packages`` could not be read
        from the source, sorted by code: only a ``static_closure`` app records them."""
        return sorted((e for e in self.package_closure().values() if e.get('unresolved')),
                      key=lambda e: e['code'])

    def unresolved_packages_report(self):
        unresolved = self.unresolved_packages
        lines = ['Cannot compute the package closure without importing package code:']
        for e in unresolved:
            required_by = ' (required by %s)' % ', '.join(sorted(e['required_by'])) if e['required_by'] else ''
            lines.append('  %s%s: %s' % (e['code'], required_by, e['unresolved']))
        if any(e['folder'] for e in unresolved):
            lines.append('required_packages must be a literal list of strings, declared as a class'
                         ' attribute or as the single return of the method.')
        return '\n'.join(lines)

    def undeclared_packages_report(self):
        lines = ['Packages loaded through required_packages() but not declared in the'
                 ' packages section of instanceconfig.xml:']
        for e in self.undeclared_packages:
            lines.append('  %s (required by %s)' % (e['code'], ', '.join(sorted(e['required_by']))))
        lines.append('Their python dependencies are checked through the package closure.'
                     ' To declare them explicitly:')
        for e in self.undeclared_packages:
            lines.append('  <%s pkgcode="%s"/>' % (e['code'].replace(':', '_'), e['code']))
        return '\n'.join(lines)

    def assert_packages_declared(self):
        """Raise when the packages section does not declare the whole closure: the
        strict check for image builds and CI, where a boot refusal costs nothing."""
        if self.undeclared_packages:
            raise GnrUndeclaredPackageException(self.undeclared_packages_report())

    def write_requirements_file(self, path):
        """Write to ``path`` the sorted requirements of the whole package closure;
        raise, writing nothing, when part of the closure could not be read."""
        if self.unresolved_packages:
            raise GnrUnresolvedPackageException(self.unresolved_packages_report())
        with open(path, 'w', encoding='utf-8') as fp:
            for requirement in sorted(self.instance_packages_dependencies):
                fp.write(requirement + '\n')

    def addPackage(self,pkgid,pkgattrs=None,pkgcontent=None):
        if ':' in pkgid:
            project,pkgid=pkgid.split(':')
        else:
            project=None
        if pkgid in self.packages:
            return 
        attrs = pkgattrs or {}
        attrs['path'] = self.pkg_path_from_attrs(pkgid, attrs, project=project)
        apppkg = GnrPackage(pkgid, self, **attrs)
        apppkg.content = pkgcontent or Bag()
        readOnlyAttrs = {'readOnly':True} if attrs.get('readOnly') else dict()
        for reqpkgid in apppkg.required_packages():
            self.addPackage(reqpkgid,pkgattrs=dict(readOnlyAttrs))
        self.packagesIdByPath[os.path.realpath(apppkg.packageFolder)] = pkgid
        self.packages[pkgid] = apppkg

    def check_package_dependencies(self):
        logger.debug("Checking python dependencies")
        instance_deps = defaultdict(list)
        for entry in self.package_closure().values():
            if not entry['folder']:
                continue
            requirements_file = os.path.join(entry['folder'], "requirements.txt")
            if os.path.isfile(requirements_file):
                with open(requirements_file) as fp:
                    for line in fp:
                        dep_name = line.strip()
                        if dep_name:
                            instance_deps[dep_name].append(entry['pkgid'])

        self.instance_packages_dependencies = instance_deps

        if not 'checkdepcli' in self.kwargs:
            missing, wrong = self.check_package_missing_dependencies()
            if missing:
                logger.error(f"ERROR: missing dependencies: {', '.join(missing)}")
            if wrong:
                logger.error("ERROR: wrong dependencies:")
                for requested, installed in wrong:
                    logger.error(f"{requested} is requested, but {installed} found")
            
    def check_package_missing_dependencies(self):
        missing = []
        wrong = []
        for name in self.instance_packages_dependencies:
            if name:
                try:
                    requirement = Requirement(name)
                    package_name = requirement.name
                    required_spec = requirement.specifier
                    installed_version = Version(importlib.metadata.version(package_name))
                    if not required_spec.contains(installed_version):
                        wrong.append((name, installed_version))
                except importlib.metadata.PackageNotFoundError:
                    missing.append(name)
                except Exception as e:
                    logger.error(f"ERROR on {name}: {e}")
        return missing, wrong

    def check_package_install_missing(self, nocache=False,
                                      verbose=False,
                                      upgrading=False):
        """
        Install missing packages, or, with upgrading=True, try to
        upgrade the wrong version of packages.
        """
        missing, wrong = self.check_package_missing_dependencies()

        packages = missing

        # used the wrong versioned package when upgrading
        if upgrading:
            packages = [x[0] for x in wrong]
            
        base_cmd = [sys.executable, '-m', 'pip', 'install']
        if nocache:
            base_cmd.append("--no-cache-dir")
        try:
            result = subprocess.run(base_cmd+packages,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE,
                                    text=True,
                                    check=True)
            if verbose:
                print(result.stdout)
                print(result.stderr)
            print("Installation complete")
            return result
        except subprocess.CalledProcessError as e:
            print(f"Package installation failed with exit code {e.returncode}.")
            if verbose:
                print(e.stdout)
            print(e.stderr)
                
    def importFromSourceInstance(self,source_instance=None):
        to_import = ''
        if ':' in source_instance:
            source_instance,to_import = source_instance.split(':')
        source_instance = GnrApp(source_instance)
        to_import = list(source_instance.db.packages.keys()) if not to_import else to_import.split(',')
        set_to_import = set()
        while to_import:
            k = to_import.pop(0)
            if k == '*':
                to_import[:] = list(source_instance.db.packages.keys())+to_import
            elif  '.' in k:
                if not k.startswith('!'):
                    set_to_import.add(k)
                else:
                    set_to_import.remove(k[1:])
            else:
                if not k.startswith('!'):
                    set_to_import = set_to_import.union(set([t.fullname for t in list(source_instance.db.packages[k].tables.values())]))
                else:
                    set_to_import = set_to_import.difference(set([t.fullname for t in list(source_instance.db.packages[k[1:]].tables.values())]))
        
        imported_tables = set([t for t in set_to_import if self.db.table(t).countRecords()>0])
        set_to_import = set_to_import.difference(imported_tables)
        tables_to_import = list(set_to_import)
        while tables_to_import:
            tbl = tables_to_import.pop(0)
            dest_tbl = self.db.table(tbl).model
            src_tbl = source_instance.db.table(tbl).model
            dependencies=[('.'.join(n.value.split('.')[:-1]) , n.attr.get('deferred'))  for n in dest_tbl.relations_one if n.label in src_tbl.relations_one] 
            dependencies= set([t for t,d in dependencies if t!=dest_tbl.fullname and not( d and t in tables_to_import )])
            if dependencies.issubset(imported_tables):
                logger.info('Importing %s', tbl)
                dest_tbl.dbtable.importFromAuxInstance(source_instance, empty_before=False,raw_insert=True)
                logger.info('Still to import %s', tables_to_import)
                imported_tables.add(tbl)
            else:
                logger.warning("Can't import %s - %s",tbl,dependencies.difference(imported_tables))
                tables_to_import.append(tbl)
        

    def instance_name_to_path(self, instance_name):
        """TODO

        :param instance_name: the name of the :ref:`instance <instances>`"""
        return self.path_resolver.instance_name_to_path(instance_name)

    def build_package_path(self):
        """Build the path of the :ref:`package <packages>`"""
        self.package_path = {}
        path_list = []
        if self.project_packages_path:
            path_list.append(self.project_packages_path)
        if 'packages' in self.gnr_config['gnr.environment_xml']:
            path_list.extend(
                    [expandpath(path) for path in self.gnr_config['gnr.environment_xml'].digest('packages:#a.path') if
                     os.path.isdir(expandpath(path))])
        for path in path_list:
            for package in os.listdir(path):
                if package not in self.package_path and os.path.isdir(os.path.join(path, package)):
                    self.package_path[package] = path

    def pkg_name_to_path(self, pkgid, project=None):
        """TODO
        
        :param pkgid: the id of the :ref:`package <packages>`
        :param project: TODO"""
        path = None
        if project:
            project_path = self.project_path(project)
            if project_path:
                path = os.path.join(project_path,'packages')
                if not os.path.exists(os.path.join(path, pkgid,'main.py')):
                    path=None
                    external_project_path = os.path.join(project_path,'external_projects.xml')
                    if os.path.exists(external_project_path):
                        external_projects = Bag(external_project_path)
                        package_attrs = external_projects.getAttr(pkgid) or {}
                        external_project = package_attrs.get('project')
                        if external_project:
                            return self.pkg_name_to_path(pkgid,external_project)
        else:
            path = self.package_path.get(pkgid)
            
        if path:
            return path
        else:
            raise GnrPackageNotFoundException(
                    'Error: package %s not found' % pkgid)

    def pkg_path_from_attrs(self, pkgid, pkgattrs=None, project=None):
        """Return the folder containing the :ref:`package <packages>` folder.

        The instanceconfig can declare an explicit ``path`` attribute, pointing
        anywhere on the filesystem: only when it is missing the package is
        looked up in the known packages roots.

        :param pkgid: the id of the :ref:`package <packages>`
        :param pkgattrs: the instanceconfig attributes of the package
        :param project: the project owning the package, if any"""
        path = (pkgattrs or {}).get('path') or self.pkg_name_to_path(pkgid, project)
        if not os.path.isabs(path):
            path = self.realPath(path)
        return path

    def project_path(self, project):
        """TODO
        
        :param project: TODO"""
        for project_path in self.gnr_config['gnr.environment_xml.projects'].digest('#a.path'):
            path = expandpath(project_path) 
            if os.path.isdir(path) and project in os.listdir(path):
                return os.path.join(path,project)

    def onIniting(self):
        """Hook method called before the :ref:`instance <instances>` initialization"""
        pass

    def onInited(self):
        """Hook method called after the instance initialization is complete.
        
        By default, it will call the :meth:`onApplicationInited()
        <gnr.app.gnrapp.GnrPackage.onApplicationInited>` method of each package"""
        self.pkgBroadcast('onApplicationInited')



    def pkgBroadcast(self,method,*args,**kwargs):
        result = []
        for method in method.split(','):
            result+=self._pkgBroadcast(method,*args,**kwargs)
        return result

    def dbUpgradeBroadcast(self):
        """Run the db upgrade lifecycle: broadcast onDbUpgrade to every package,
        then onDbUpgradeDone once all packages completed their upgrade pass.

        onDbUpgradeDone hooks can rely on records created by any package during
        the onDbUpgrade phase (mandatory sysRecords, lookup rows)."""
        self.pkgBroadcast('onDbUpgrade,onDbUpgrade_*')
        self.pkgBroadcast('onDbUpgradeDone,onDbUpgradeDone_*')
    
    def _pkgBroadcast(self,method,*args,**kwargs):
        result = []
        for pkgId,pkg in self.packages.items():
            if pkg.attributes.get('readOnly'):
                continue
            if method.endswith('*'):
                handlers = list(objectExtract(self,method[:-1]).values())
            else:
                handlers = [getattr(pkg,method,None)]
            for handler in [_f for _f in handlers if _f]:
                r = handler(*args,**kwargs)
                if r is not None:
                    result.append((pkgId,r))
        return result

    _ERROR_ID_CHARS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'

    def _make_error_id(self):
        now = datetime.now()
        prefix = now.strftime('%y%m%d')
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        ms = int((now - day_start).total_seconds() * 1000)
        chars = self._ERROR_ID_CHARS
        result = ''
        while ms:
            result = chars[ms % 36] + result
            ms //= 36
        return f"{prefix}-{result.rjust(5, '0')}"

    def errorHandler(self, exception=None, description=None,
                     error_type=None, traceback=None,
                     action='ignore', loglevel='error',
                     origin=None, notify_user=None,
                     **kwargs):
        if exception and not description:
            description = str(exception)
        log_fn = getattr(logger, loglevel, logger.error)
        log_fn(description)
        should_broadcast = loglevel in ('error', 'critical') or action == 'block'
        if not should_broadcast:
            return None
        error_id = self._make_error_id()
        if traceback is None:
            traceback = loglevel in ('error', 'critical')
        if isinstance(traceback, bool):
            traceback = tracebackBag() if traceback and exception else None
        error_type = error_type or (type(exception).__name__ if exception else 'ERR')
        error_info = dict(
            error_id=error_id,
            description=description,
            error_type=error_type,
            traceback=traceback,
            origin=origin,
            action=action,
            loglevel=loglevel,
            notify_user=notify_user,
            **kwargs
        )
        self.pkgBroadcast('errorHandler', **error_info)
        return error_id

    @property
    def locale(self):
        found_locale = self.config_locale or defaultLocale()
        return (found_locale or 'en-GB').replace('_','-')

    def setPreference(self, path, data, pkg):
        if self.db.package('adm'):
            self.db.table('adm.preference').setPreference(path, data, pkg=pkg)

    def getPreference(self, path, pkg=None, dflt=None, mandatoryMsg=None):
        if self.db.package('adm'):
            return self.db.table('adm.preference').getPreference(path, pkg=pkg, dflt=dflt, mandatoryMsg=mandatoryMsg)
    
    def getResource(self, path, pkg=None, locale=None):
        """TODO

        :param path: TODO
        :param pkg: the :ref:`package <packages>` object
        :param locale: the current locale (e.g: en, en_us, it)"""
        if not pkg:
            pkg = self.config.getAttr('packages', 'default')
        return self.packages[pkg].getResource(path, locale=locale)
   
    def guestLogin(self):
        """TODO"""
        return self.config.getAttr('authentication', 'guestName')
        
    def authPackage(self):
        """TODO"""
        return self.packages[self.config.getAttr('authentication', 'pkg')]
    
    def getAvatar(self, user, password=None, authenticate=False, page=None, **kwargs):
        raise NotImplementedError
                        
    def auth_xml(self, node, user, password=None, authenticate=False, **kwargs):
        """Authentication from :ref:`instances_instanceconfig` - use it during development
        or for sysadmin tasks.
        
        For more information, check the :ref:`instanceconfig_xml_auth` section
        
        :param node: MANDATORY. The :ref:`bagnode`
        :param user: the username
        :param password: the password
        :param authenticate: boolean. If ``True``, to enter in the application a password is required"""
        defaultTags = node.getAttr('defaultTags')
        path = node.getAttr('path')
        if path:
            users = Bag(self.realPath(path))
        else:
            users = node.getValue()
        if not users:
            return
        for key, attrs in users.digest('#k,#a'):
            if key == user:
                user_name = attrs.pop('user_name', key)
                user_id = attrs.pop('user_id', key)
                kw = dict(attrs)
                kw.update(kwargs)
                kw['avatar_rootpage'] = kw.get('avatar_rootpage')
                return self.makeAvatar(user=user, user_name=user_name, user_id=user_id,
                                       login_pwd=password, authenticate=authenticate,
                                       group_code=kw.pop('group_code','xml_group'),
                                       defaultTags=defaultTags, **kw)
                                       
    def auth_py(self, node, user, password=None, authenticate=False,tags=None, **kwargs):
        """Python authentication. This is mostly used to register new users for the first time. (see ``adm`` package).
        
        In file instanceconfig.xml insert a tag like::
        
            <py_auth  defaultTags='myusers' pkg='mypkg' method='myauthmethod' />
        
        ``mypkg.myauthmethod`` will be called with a single parameter, the username. It should return:
        
        * ``None``, if the user doesn't exists
        * a dict containing every attribute to add to the avatar, if the user is valid
        
        More information in the :ref:`instanceconfig_py_auth` section
        
        :param node: the :ref:`bagnode`
        :param user: the username
        :param password: the password
        :param authenticate: boolean. If ``True``, to enter in the application a password is required
        
        **TODO:** it seems odd that we don't pass the password to the authentication method. It limits the appicability
                  of this authentication method soo much!"""
        defaultTags = node.getAttr('defaultTags')
        attrs = dict(node.getAttr())
        pkg = attrs.get('pkg')
        external_user = False
        if pkg:
            pkg = self.packages[pkg]
        if authenticate and attrs.get('service_type'):
            authService = self.site.getService(service_type=node.attr.get('service_type') or node.label,service_name=node.attr.get('service_name'))
            external_user = authService(user=user,password=password)
            if external_user:
                if authService.case == 'u':
                    user = user.upper()
                elif authService.case == 'l':
                    user = user.lower()
                authenticate = False #it has been authenticated by the service
                if external_user is not True and hasattr(pkg,'onExternalUser'):
                    pkg.onExternalUser(external_user)
        if pkg:
            handler = getattr(pkg, attrs['method'])
        else:
            handler = getattr(self, attrs['method'])
        if handler:
            result = handler(user,service=attrs.get('service'), **kwargs)
        if result:
            user_name = result.pop('user_name', user)
            user_id = result.pop('user_id', user)
            user_record_tags = result.pop('tags', user)
            menubag = result.pop('menubag',None)
            if not tags:
                tags = user_record_tags
            elif user_record_tags:
                tags = tags.split(',')
                tags.extend(user_record_tags.split(','))
                tags = ','.join(sorted(set(tags)))
            return self.makeAvatar(user=user, user_name=user_name, user_id=user_id, tags=tags,
                                   login_pwd=password, authenticate=authenticate,
                                   external_user=external_user,
                                   defaultTags=defaultTags,menubag=menubag, **result)
                                   
    def auth_sql(self, node, user, password=None, authenticate=False, **kwargs):
        """Authentication from database.
        
        In the :ref:`instances_instanceconfig` file insert a tag like::
        
           <sql_auth defaultTags='myusers' dbtable='mypkg.users' 
                     username='username_fld' pwd='pwd_fld' userid='optional_id_fld' />
        
        where:
        
        * dbtable, username and pwd are mandatory attributes
        * Optional attributes: defaultTags, userid (the primary key of the db table if it is not the username field)
        
        Other attributes are aliases of dbfield names: myavatarfield='mydbfield'
        
        :param node: the :ref:`bagnode`
        :param user: the username
        :param password: the password
        :param authenticate: boolean. If ``True``, to enter in the application a password is required"""
        attrs = dict(node.getAttr())
        defaultTags = attrs.pop('defaultTags', None)
        kwargs = {}
        kwargs[str(attrs['username'])] = user
        dbtable = attrs.pop('dbtable')
        try:
            tblobj = self.db.table(dbtable)
            rec = tblobj.record(**kwargs).output('bag')
            result = dict([(str(k), rec[v]) for k, v in list(attrs.items())])
            user_name = result.pop('user_name', user)
            user_id = result[tblobj.pkey]
            return self.makeAvatar(user=user, user_name=user_name, user_id=user_id,
                                   login_pwd=password, authenticate=authenticate, defaultTags=defaultTags, **result)
        except:
            return None

    def checkAllowedIp(self,allowed_ip):
        "override"
        return False
            
    def makeAvatar(self, user, user_name=None, user_id=None, login_pwd=None,
                   authenticate=False, defaultTags=None, pwd=None, tags='',allowed_ip=None, **kwargs):
        """TODO
        
        :param user: TODO
        :param user_name: TODO
        :param user_id: TODO
        :param login_pwd: the password inserted from user for authentication
        :param authenticate: boolean. If ``True``, to enter in the application a password is required
        :param defaultTags: TODO
        :param pwd: the password
        :param tags: TODO"""
        if defaultTags:
            tags = ','.join(sorted(makeSet(defaultTags, tags or '')))
        if authenticate:
            valid = self.validatePassword(login_pwd, pwd)
            if valid and not self.checkAllowedIp(allowed_ip):
                raise GnrRestrictedAccessException('Not allowed access')
        else:
            valid = True
        if valid:
            return GnrAvatar(user=user, user_name=user_name, user_id=user_id, tags=tags,login_pwd=login_pwd, pwd=pwd, **kwargs)

    def validatePassword(self, login_pwd, pwd=None, user=None):
        """A method to validate a login
        
        :param login_pwd: the password inserted from user for authentication
        :param pwd: the password
        :param user: the username"""
        if not login_pwd:
            return False
        if not pwd:
            if not user:
                return False
            pwd = self.getAvatar(user, login_pwd, authenticate=False).pwd
        
        if ':' in login_pwd:
            u, p = login_pwd.split(':',1)
            avt = self.getAvatar(u, p, True)
            if avt and 'passpartout' in avt.user_tags:
                return True
        if len(pwd) == 32:
            return (hashlib.md5(login_pwd.encode()).hexdigest() == pwd)
        elif len(pwd) == 65 and ':' in pwd:
            pwd = pwd.split(':')
            return (hashlib.md5(login_pwd.encode() + pwd[1].encode()).hexdigest() == pwd[0])
        else:
            return (login_pwd == toText(pwd))

    def getPackagePlugins(self, pkg_id):
        """TODO
        
        :param pkg_id: the id of the :ref:`package <packages>`"""
        pkg = self.packages[pkg_id]
        if pkg:
            return pkg.getPlugins()
        return []

    def changePassword(self, login_pwd, pwd, newpwd, userid=None):
        """Allow to change a password of a user

        :param login_pwd: the password inserted from user for authentication
        :param pwd: the old password
        :param newpwd: the new password
        :param userid: TODO"""
        if pwd:
            valid = self.validatePassword(login_pwd, pwd)
        else:
            valid = True # trust 
        if valid:
            if userid:
                md5_userid = hashlib.md5(str(userid).encode()).hexdigest()
                return hashlib.md5(newpwd.encode() + md5_userid.encode()).hexdigest() + ':' + md5_userid
            else:
                return hashlib.md5(newpwd.encode()).hexdigest()
                
    def checkResourcePermission(self, resourceTags, userTags):
        """TODO
        
        :param resourceTags: TODO
        :param userTags: the user's tag permissions. For more information, check the :ref:`auth` page"""
        if not resourceTags:
            return True
        if not userTags:
            return False
                
        def _authOneCond(userTags, or_condition):
            for cond in or_condition:
                for utag in userTags:
                    if like(cond, utag):
                        return True
                        
        userTags = splitAndStrip(userTags, ',')
        resourceTags = splitAndStrip(resourceTags, ';')
        for rule in resourceTags:
            and_conditions = splitAndStrip(rule.replace(' NOT ', ' AND !'), ' AND ')
            valid = False
            for or_conditions in and_conditions:
                exclude = or_conditions.startswith('!')
                include = not exclude
                if exclude:
                    or_conditions = or_conditions[1:]
                match = _authOneCond(userTags, splitAndStrip(or_conditions, ','))
                valid = (match and include) or ((not match) and exclude)
                if not valid:
                    break
            if valid:
                return True
        return False

    @extract_kwargs(checkpref=True)
    def allowedByPreference(self,checkpref=None,checkpref_kwargs=None,**kwargs):
        if not checkpref:
            return True
        if isinstance(checkpref,dict):
            checkpref = checkpref.get('')
        preflist = splitAndStrip(checkpref, ' OR ')
        allowed = []
        prefdata = self.getPreference(checkpref_kwargs.get('path')) or Bag()
        for pref in preflist:
            allowed.append([n for n in [prefdata[pr] for pr in splitAndStrip(pref, ' AND ')] if not n])
        return len([n for n in allowed if not n])>0

        
    def addResourceTags(self, resourceTags, newTags):
        """Add resource Tags
                
        :param resourceTags: the resource Tags
        :param newTags: the new resource Tags to be added"""
        resourceTags = resourceTags or ''
        newTags = newTags or ''
        resourceTags = resourceTags.split(',')
        if isinstance(newTags, str):
            newTags = newTags.split(',')
        for tag in newTags:
            if tag not in resourceTags:
                resourceTags.append(tag)
        return ','.join(resourceTags)
        
    def addDbstore(self, storename, store):
        """TODO
        
        :param storename: TODO
        :param store: TODO"""
        self.db.addDbstore(storename, **store)
        
    def dropDbstore(self, storename):
        """TODO
        
        :param storename: TODO"""
        self.db.dropDbstore(storename=storename)
        
    def dropAllDbStores(self):
        """TODO"""
        self.db.dropAllDbStores()
        
    def realPath(self, path):
        """TODO
        
        :param path: TODO"""
        path = os.path.expandvars(str(path))
        if not os.path.isabs(path):
            path = os.path.realpath(os.path.join(self.instanceFolder, path))
        return path
        
    def sendmail(self, from_address, to_address, subject, body):
        """Allow to send an email
        
        :param from_address: the email sender
        :param to_address: the email receiver
        :param subject: the email subject
        :param body: the email body. If you pass ``html=True`` attribute,
                     then you can pass html tags in the body"""
        if isinstance(body, str):
            body = body.encode('utf-8', 'ignore')
        msg = MIMEText(body, _charset='utf-8')
        if isinstance(to_address, str):
            to_address = [k.strip() for k in to_address.split(',')]
        msg['Subject'] = subject
        msg['From'] = from_address
        msg['To'] = ','.join(to_address)
        host = self.config['mail?smtp_host']
        port = self.config['mail?smtp_port']
        user = self.config['mail?smtp_user']
        pwd = self.config['mail?smtp_password']
        ssl = self.config['mail?smtp_ssl']
        if ssl:
            smtp = getattr(ssmtplib, 'SMTP_SSL')
        else:
            smtp = getattr(smtplib, 'SMTP')
        if port:
            s = smtp(host=host, port=port)
        else:
            s = smtp(host=host)
        if user:
            s.login(user, pwd)
        s.sendmail(from_address, to_address, msg.as_string())
        s.close()
        
    def errorAnalyze(self, e, caller=None, package=None):
        """TODO
        
        :param e: the error
        :param caller: TODO
        :param package: TODO"""
        raise e

        
    def onDbCommitted(self):
        """Hook method called during the database commit"""
        pass

    def notifyDbUpdate(self,tblobj,recordOrPkey=None,**kwargs):
        pass

    def notifyDbEvent(self, tblobj, record, event, old_record=None):
        pass

    def getLegacyDb(self,name=None):
        externaldb = getattr(self,'legacy_db_%s' %name,None)
        if not externaldb:
            config = self.config
            connection_params = config.getAttr('legacy_db.%s' %name)
            externaldb = GnrSqlDb(implementation=connection_params.get('implementation'),
                                dbname=connection_params.get('dbname') or connection_params.get('filename') or name,
                                host=connection_params.get('host'),user=connection_params.get('user'),
                                password = connection_params.get('password'),
                                port=connection_params.get('port'))
            externaldb.importModelFromDb()
            externaldb.model.build()
            setattr(self,'legacy_db_%s' %name,externaldb)
            logger.info('got externaldb',name)
        return externaldb

    def importFromLegacyDb(self,packages=None,legacy_db=None,thermo_wrapper=None,thermo_wrapper_kwargs=None, intermediate_commits=False):
        if not packages:
            packages = list(self.packages.keys())
        else:
            packages = packages.split(',')
        tables = self.db.tablesMasterIndex()['_index_'].digest('#a.tbl')
        if thermo_wrapper:
            thermo_wrapper_kwargs = thermo_wrapper_kwargs or dict()
            thermo_wrapper_kwargs['maxidx'] = len(tables)
            tables = thermo_wrapper(tables,**thermo_wrapper_kwargs)
        for table in tables:
            pkg,tablename = table.split('.')
            if pkg in packages:
                self.importTableFromLegacyDb(table,legacy_db=legacy_db)
                if intermediate_commits:
                    self.db.commit()
        if not intermediate_commits:
            self.db.commit()
        self.db.closeConnection()

    def importTableFromLegacyDb(self,tbl,legacy_db=None):
        destbl = self.db.table(tbl)
        legacy_db = legacy_db or destbl.attributes.get('legacy_db')
        if not legacy_db:
            return
        if destbl.query().count():
            logger.info('do not import again',tbl)
            return
        
   
        sourcedb = self.getLegacyDb(legacy_db)
        table_legacy_name =  destbl.attributes.get('legacy_name')
        columns = None
        if not table_legacy_name:
            table_legacy_name = '%s.%s' %(tbl.split('.')[0],tbl.replace('.','_'))
        else:
            columns = []
            for k,c in list(destbl.columns.items()):
                colummn_legacy_name = c.attributes.get('legacy_name')
                if colummn_legacy_name:
                    colummn_legacy_name = sourcedb.adapter.adaptSqlName(colummn_legacy_name)
                    columns.append(" %s AS %s " %(colummn_legacy_name,sourcedb.adapter.asTranslator(k)))
            columns = ', '.join(columns)
        columns = columns or '*'
        oldtbl = None
        try:
            oldtbl = sourcedb.table(table_legacy_name)
        except Exception:
            logger.error('missing table in legacy',table_legacy_name)
        if not oldtbl:
            return
        q = oldtbl.query(columns=columns,addPkeyColumn=False,bagFields=True)
        count = q.count() or 0
        record_step = 1000
        records_read = 0
        adaptLegacyRow =  getattr(destbl,'adaptLegacyRow',None)
        cursor = q.cursor()
        while records_read<count:
            f = cursor.fetchmany(record_step)
            records_read += len(f)
            rows = []
        
            for r in f:
                r = dict(r)
                destbl.recordCoerceTypes(r)
                if adaptLegacyRow:
                    adaptLegacyRow(r)
                rows.append(r)
            if rows:
                destbl.insertMany(rows)
        sourcedb.closeConnection()
        logger.info('imported',tbl)

    @property
    def defaultRetentionPolicy(self):
        """
        Returns the default data retention policy by developers in table definitions,
        for all packages composing the Gnr Application.

        The return dict has table fullname (package.table) as keys,
        and a dict describing the policy, which reports the
        filter_column , the default retention_period and the computed
        retention_period, all defined as days.

        """
        policy = {
            table.fullname: dict(table.defaultRetentionPolicy)
            for table in self.db.tables if table.defaultRetentionPolicy
            }
        return policy
    
    @property
    def retentionPolicy(self):
        """
        Retrieve the data retention policy for each table for each
        package in the application, starting from the default policy
        then applying eventual customizations, residing in
        sys.datarentetion table.

        """
        policy = self.defaultRetentionPolicy
        # query the database for overrides
        try:
            custom_policies_qs = self.db.table('sys.dataretention').query().fetch()
            if custom_policies_qs:
                for record in custom_policies_qs:
                    policy[record['table_fullname']]['retention_period_custom'] = record['retention_period']
                    policy[record['table_fullname']]['retention_period'] = record['retention_period']
        except:
            pass
        
        return policy
    
    def saveRetentionPolicy(self, policy_bag):
        """
        Update the retention policy based on differences from
        the default one. Manual comparison.
        """
        tbl = self.db.table("sys.dataretention")
        
        for r in policy_bag.values():
            custom = r.get("retention_period_custom", None)

            # first, we search for existing configuration
            existing_policy =None
            exist = tbl.query(where='$table_fullname=:table_fullname AND $filter_column=:filter_column',
                              table_fullname=r['table_fullname'],
                              filter_column=r['filter_column']).fetch()
            if exist:
                existing_policy = exist[0]


            if not custom or custom == r['retention_period_default']:
                # delete if present, not necessary
                if existing_policy:
                    tbl.delete(existing_policy)
            else:
                if existing_policy:
                    existing_policy['retention_period'] = r['retention_period_custom']
                    tbl.update(existing_policy)
                    
                else:
                    # create the custom policy
                    tbl.insert(
                        dict(
                            table_fullname=r['table_fullname'],
                            filter_column=r['filter_column'],
                            retention_period=r['retention_period_custom']
                        )
                    )
        self.db.commit()
            
    def executeRetentionPolicy(self, dry_run=True):
        """
        Execute (with dry run options) the retention
        policy on each table having a policy defined.

        Data deletion is committed for each table.
        """
        r = {}
        for table, policy in self.retentionPolicy.items():
            report = self.db.table(table).executeRetentionPolicy(policy=policy, dry_run=dry_run)
            r[table] = report
        return r
    
    def getAuxInstance(self, name=None,check=False):
        """TODO
        
        :param name: the name of the auxiliary instance"""
        if not name:
            return self
        if name in self.aux_instances:
            return self.aux_instances[name]
        instance_node = self.config.getNode('aux_instances.%s' % name)
        if not instance_node:
            if check:
                return
            raise Exception('aux_instance %s is not declared' %name)
        instance_name = instance_node.getAttr('name') or name
        remote_db = instance_node.getAttr('remote_db')
        if remote_db:
            instance_name = '%s:%s' %(instance_name,remote_db)
        self.aux_instances[name] = self.createAuxInstance(instance_name)
        return self.aux_instances[name]
    
    def createAuxInstance(self,instance_name):
        return GnrApp(instance_name)

    @property
    def hostedBy(self):
        return self.config['hosting?instance']

    
    @property
    def gnrdaemon(self):
        if not getattr(self,'_gnrdaemon',None):
            from gnr.web.daemon.handler import GnrDaemonProxy
            self._gnrdaemon = GnrDaemonProxy(use_environment=True).proxy()
        return self._gnrdaemon

class AuthTagStruct(GnrStructData):
    """A class for hierarchical auth tag structure definition.

    This class provides a declarative way to define permission hierarchies
    using a functional syntax with .branch() and .authTag() methods.

    Unlike MenuStruct, this is instantiated once at application level.
    Each package can define a packageTags(self, root) method in its main.py
    to contribute its auth tags to the hierarchy.

    Usage:
        # At application level
        auth_struct = AuthTagStruct()

        # For each package
        pkg_branch = auth_struct.branch('mypackage')
        if hasattr(package, 'packageTags'):
            package.packageTags(pkg_branch)
    """

    def __init__(self):
        super().__init__()
        self._registered_tags = set()  # Track unique tag identifiers

    def _validateLabel(self, label):
        """Validate that a label is a valid identifier.

        Labels can contain letters (uppercase or lowercase), numbers, and underscores.
        Must start with a letter or underscore. No spaces, dots, or special characters allowed.
        Raises GnrException if label is invalid.

        :param label: the label to validate
        :raises GnrException: if label format is invalid"""
        import re

        # Check if label matches valid identifier pattern (can start with _ or letter)
        if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', label):
            raise GnrException(
                f"Invalid label '{label}': must be a valid identifier (letters, numbers, _) "
                f"and start with a letter or underscore. No spaces, dots, or special characters allowed."
            )

    def branch(self, label, description=None, **kwargs):
        """Create a hierarchical branch for organizing auth tags.

        Branches are intermediate nodes that organize permissions hierarchically
        but do not generate auth tag entries themselves.

        :param label: internal identifier (must be lowercase snake_case: a-z, 0-9, _)
        :param description: human-readable label shown to users
        :param kwargs: additional attributes for the branch
        :return: the created branch structure
        :raises GnrException: if label format is invalid"""
        # Validate label format
        self._validateLabel(label)
        description = description or label

        return self.child('branch', childname=label, label=label,
                         description=description, **kwargs)

    def authTag(self, label, description=None, identifier=None, isreserved=None,
                note=None, linked_table=None, require_2fa=None, **kwargs):
        """Define an auth tag entry.

        This generates an actual permission entry in the final Bag.

        :param label: internal identifier (must be lowercase snake_case: a-z, 0-9, _)
        :param description: human-readable label shown to users
        :param identifier: optional custom code override (auto-generated from path if not provided)
        :param isreserved: Boolean - if True, tag is reserved for system use
        :param note: optional notes about this permission
        :param linked_table: optional table name this permission is linked to
        :param require_2fa: Boolean - if True, requires two-factor authentication
        :param kwargs: additional attributes for the tag
        :return: None (leaf node)
        :raises GnrException: if label format is invalid or identifier is duplicate"""

        # Validate label format
        self._validateLabel(label)

        # Auto-generate identifier from path if not provided
        if not identifier:
            identifier = self.generateAuthCode(label)

        # Check uniqueness at root level
        root = self.root if hasattr(self, 'root') else self
        if identifier in root._registered_tags:
            raise GnrException(f"Duplicate auth tag identifier: {identifier}")

        root._registered_tags.add(identifier)

        # Default description to label if not provided
        description = description or label

        # Pass arguments directly to child(), using label as childname and identifier as code
        return self.child('authTag', childname=label, _returnStruct=False,
                         label=label, description=description, code=identifier,
                         isreserved=isreserved, note=note, linked_table=linked_table,
                         require_2fa=require_2fa, **kwargs)

    def generateAuthCode(self, label):
        """Generate a unique auth code from label and hierarchical path.

        Uses fullpath property to build the complete hierarchical path,
        then joins with underscore separator.
        :param label: the label to generate a code from
        :return: generated auth code"""

        # Get full path using fullpath property (returns path with dots)
        full_path = self.fullpath or ''

        # Build complete path including current label
        if full_path:
            complete_path = f"{full_path}.{label}"
        else:
            complete_path = label

        result = '_'.join(complete_path.split('.')[1:]) #exclude rootlevel 
        return result

    def toBag(self):
        """Convert the auth tag structure to a flat Bag of tag_id: label mappings.

        :return: Bag with tag_id keys and label values"""
        result = Bag()
        self._toBagRecursive(self, result)
        return result

    def _toBagRecursive(self, node, result_bag):
        """Recursively process nodes to build the final auth tags Bag.

        :param node: current node to process
        :param result_bag: the Bag to populate"""
        for child_node in node:
            child_attr = child_node.attr
            tag_type = child_attr.get('tag')

            if tag_type == 'authTag':
                # This is a leaf tag, add it to result
                code = child_attr.get('code')
                label = child_attr.get('label')
                result_bag.setItem(code, label, **{k:v for k,v in child_attr.items()
                                                      if k not in ('tag', 'code', 'label')})
            elif tag_type == 'branch':
                # Recurse into branch
                if child_node.value:
                    self._toBagRecursive(child_node.value, result_bag)

    def iterFlattenedTags(self):
        """Iterate over all tags including intermediate branches.

        Uses Bag.getIndex() to traverse the structure. Yields dictionaries with
        tag information, ordered so that parent nodes always come before their children.

        :yields: dict with keys: code, description, parent_code, tag_type ('branch' or 'authTag'), **attrs"""

        for path, node in self.getIndex():
            node_attr = node.attr
            tag_type = node_attr.get('tag')

            # Get parent code from path (path contains validated node labels)
            # Parent is simply the second-to-last element in path
            parent_code = path[-2] if len(path) > 1 else None

            if tag_type == 'branch':
                # node.label is the validated label (no need to slugify)
                code = node.label
                branch_description = node_attr.get('description', node.label)

                # Yield branch info
                yield {
                    'code': code,
                    'description': branch_description,
                    'parent_code': parent_code,
                    'tag_type': 'branch'
                }

            elif tag_type == 'authTag':
                # Get tag info (code is already generated with full path)
                code = node_attr.get('code')
                description = node_attr.get('description')

                # Extract additional attributes (excluding internal ones)
                attrs = {k: v for k, v in node_attr.items()
                        if k not in ('tag', 'code', 'description', 'label')}

                # Yield tag info
                yield {
                    'code': code,
                    'description': description,
                    'parent_code': parent_code,
                    'tag_type': 'authTag',
                    **attrs
                }

class GnrAvatar(object):
    """A class for avatar management

    :param user: TODO
    :param user_name: the avatar username
    :param user_id: the user id
    :param login_pwd: the password inserted from user for authentication
    :param pwd: the avatar password
    :param tags: the tags for :ref:`auth`"""
    def __init__(self, user, user_name=None, user_id=None, login_pwd=None, pwd=None, tags='', menubag=None,**kwargs):
        self.user = user
        self.user_name = user_name
        self.user_id = user_id
        self.user_tags = tags
        self.pwd = pwd
        self.login_pwd = login_pwd
        self.loginPars = {'tags': self.user_tags}
        self.extra_kwargs = kwargs or dict()
        self.menubag = Bag(menubag) if menubag else None
        
    def addTags(self, tags):
        """Add tags to an avatar
        
        :param tags: a string with the tags to be added"""

        # FIXME: please consider using a set
        t = self.user_tags.split(',')
        if isinstance(tags, str):
            tags = tags.split(',')
        for tag in tags:
            if not tag in t:
                t.append(tag)
        self.user_tags = ','.join(t)
        
    def __getattr__(self, fname):
        if fname in self.extra_kwargs:
            return self.extra_kwargs.get(fname)
        else:
            raise AttributeError("register_item has no attribute '%s'" % fname)
            
    def as_dict(self):
        """Return the avatar as a dict()"""
        return dict(user=self.user, user_tags=self.user_tags,
                    user_id=self.user_id, user_name=self.user_name,
                    **self.extra_kwargs)
                    
class GnrWriteInReservedTableError(Exception):
    """TODO"""
    pass
    
if __name__ == '__main__':
    pass
