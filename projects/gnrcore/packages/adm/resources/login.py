# -*- coding: utf-8 -*-

# frameindex.py
# Created by Francesco Porcari on 2011-04-06.
# Copyright (c) 2011 Softwell. All rights reserved.
# Frameindex component

from datetime import date
from time import time

from gnr.core.gnrdecorator import customizable
from gnr.core.gnrdecorator import public_method
from gnr.core.gnrbag import Bag
from gnr.app import pkglog as logger
from gnr.core.gnrlang import GnrException
from gnr.app.gnrapp import GnrRestrictedAccessException
from gnr.web.gnrwebpage import BaseComponent
from gnr.web.gnrwebstruct import struct_method
from gnr.web.loginfields import (client_only_keys, collect_login_rpcs, form_derived_values, form_value_keys,
                                 trusted_rootenv)
from gnr.web.gnrgenroapp import connector_config, site_user

CONFIRMABLE_STATUSES = ('invt', 'new', 'wait')


        
class LoginComponent(BaseComponent):
    py_requires = 'public:PublicBase'
    css_requires = 'login'
    js_requires = 'login'
    login_error_msg = '!!Invalid login'
    new_window_title = '!!New Window'
    auth_workdate = 'admin'
    auth_page = 'user'
    login_splash_url = None
    closable_login = False
    loginBox_kwargs = dict()
    external_verified_user = None

    @customizable
    def loginDialog(self,pane,gnrtoken=None,closable_login=None,**kwargs):
        closable_login = self.closable_login if closable_login is None else closable_login
        doLogin = self.avatar is None and self.auth_page
        if doLogin and not kwargs.get('new_window'):
            self.login_claimExternalUser()
        if doLogin and not closable_login and self.login_splash_url:
            pane.css('.dijitDialogUnderlay.lightboxDialog_underlay',"opacity:0;")
            if self.login_splash_url:
                pane.iframe(height='100%', width='100%', src=self.getResourceUri(self.login_splash_url), border='0px') 
        loginKwargs = dict(_class='lightboxDialog loginDialog' if self.loginPreference('login_flat') else 'lightboxDialog') 
        loginKwargs.update(self.loginBox_kwargs)

        dlg = pane.dialog(subscribe_openLogin="this.widget.show()",
                          subscribe_closeLogin="this.widget.hide()",**loginKwargs)
        box = dlg.div(**self.loginboxPars())
        if closable_login:
            dlg.div(_class='dlg_closebtn',connect_onclick='PUBLISH closeLogin;')
        login_title = self.loginPreference('login_title')
        new_window_title = self.loginPreference('new_window_title')

        #login_title = login_title or '!!Login'
        #new_window_title = new_window_title or '!!New Window'
        wtitle =  login_title if doLogin else new_window_title
        self.login_commonHeader(box,title=wtitle,subtitle=self.loginPreference('login_subtitle'))
        self.loginDialog_center(box,doLogin=doLogin,gnrtoken=gnrtoken,dlg=dlg,closable_login=closable_login)
        footer = self.login_commonFooter(box)
        self.loginDialog_bottom_left(footer.leftbox,dlg)
        self.loginDialog_bottom_right(footer.rightbox,dlg)
        if doLogin:
            self.callPackageHooks('loginExtra',box)
        return box

    def login_commonFooter(self,pane):
        return pane.slotBar('leftbox,*,rightbox',height='3em',padding='0.5em 0')


    def login_commonHeader(self,pane,title=None,subtitle=None):
        pane = pane.div(margin_top='0.5em')
        pane.div(text_align='center',_class='login_logo').cover_logo()
        if title:
            pane.div(title,_class='index_logintitle')
        if subtitle:
            pane.div(subtitle,_class='index_loginsubtitle')

    def loginDialog_bottom_left(self,pane,dlg):
        if self.loginPreference('forgot_password'):
            pane.lightbutton('!!Lost password',action='FIRE lost_password_dlg;',
                            _class='login_option_btn',tabindex=-1)
            pane.dataController("dlg_login.hide();dlg_lp.show();",_fired='^lost_password_dlg',
            dlg_login=dlg.js_widget,dlg_lp=self.login_lostPassword(pane,dlg).js_widget)
        if self.loginPreference('new_user'):
            self.login_newUser(pane)
            pane.lightbutton('!!New User',action='genro.publish("closeLogin");genro.publish("openNewUser");',
                            _class='login_option_btn',tabindex=-1)

    def loginDialog_bottom_right(self,pane,dlg):
        pane.button('!!Enter',action='FIRE do_login_check',_class='login_confirm_btn',focusOnTab=True)

    def loginDialog_center(self,pane,doLogin=None,gnrtoken=None,dlg=None,closable_login=None):
        fb = pane.div(_class='login_form_container').formlet(cols=1,onEnter='FIRE do_login_check;',
                                datapath='gnr.rootenv',width='100%')
        rpcmethod = self.login_newWindow
        start = 0
        if doLogin:
            start = 4
            tbuser = fb.textbox(value='^_login.user',lbl='!!Username',
                                nodeId='tb_login_user',autocomplete='username',disabled=self.external_verified_user,
                                hidden='^_login.device_user',
                                validate_onAccept="""genro.publish('onUserEntered',{username:value})""")
            # the user named by the GenroApp signature: fixed, only the password is typed
            fb.div('^_login.device_user',lbl='!!Username',nodeId='tb_login_device_user',
                   hidden='^_login.device_user?=!#v')
            tbpwd = fb.PasswordTextBox(value='^_login.password',lbl='!!Password',hidden=self.external_verified_user,
                                    nodeId='tb_login_pwd',autocomplete='current-password')
            fb.filteringSelect(value='^_login.group_code',storepath='gnr.avatar.login_groups',
                    storeid='.code',storecaption='.description',
                    validate_notnull='^.group_selector_mandatory',
                    disabled='^.group_selector?=!#v',
                    hidden='^.group_selector?=!#v',
                    lbl='!![en]Group',
                    validate_onAccept="""
                    if(userChange){
                        let avatar_group_code = GET gnr.avatar.group_code;
                        if(avatar_group_code!=value){
                            FIRE _login.checkAvatar;
                        }
                    }
                    """
                    )
            fb.dataController("""
                SET _login.password = null;
                SET _login.group_code = null;
                SET .group_selector = false;  
                SET gnr.avatar = null;
            """,
                _changed_user='^_login.user',_userChanges=True
            )
            fb.dataController("""if(user && pwd && avatar_user==user){
                FIRE do_login;
            }else{
                user = user || tbuser.widget.getValue();
                pwd = pwd || tbpwd.widget.getValue() || external_verified_user;
                PUT _login.user = user;
                PUT _login.password = pwd;
                FIRE _login.checkAvatar;
            }
            
            """,_fired='^do_login_check',user='=_login.user',avatar_user='=gnr.avatar.user',
                        tbuser=tbuser,tbpwd=tbpwd,external_verified_user=self.external_verified_user,
                        pwd='=_login.password')

            pane.dataRpc(self.login_checkAvatar,
                        user='^_login.user',
                        password='^_login.password',
                        group_code='=_login.group_code',
                        _fired='^_login.checkAvatar',
                        _onCalling="""
                        SET gnr.avatar = null;
                        kwargs.serverTimeDelta = genro.serverTimeDelta;
                        this._explicitCheck = !!(_node && _node.label=='checkAvatar');
                        """,
                        device_user='=_login.device_user',
                        _if='user&&(password||device_user==user)',
                        _fb = fb,
                        _error_msg=self.login_error_msg,
                        _onResult="""LoginComponent.onCheckAvatar(kwargs._fb,result,kwargs._error_msg,this._explicitCheck)""",
                        sync=True,_POST=True,
                        _userChanges=True)
            if connector_config(self.application):
                # GenroApp opened from "Open with GenroApp" in the browser: the ticket in the URL
                # logs in the user of the browser page without the password
                pane.dataController("LoginComponent.ticketLogin(fb,dlg,ticket_rpc);",_onBuilt=True,
                                    fb=fb,dlg=dlg.js_widget,ticket_rpc=self.login_ticketLogin)
            if self.login_genroappDevice():
                pane.dataController("LoginComponent.deviceLogin(fb,dlg,challenge_rpc,login_rpc);",_onBuilt=True,
                                    fb=fb,dlg=dlg.js_widget,
                                    challenge_rpc=self.login_deviceChallenge,login_rpc=self.login_deviceLogin)
            # the ticket and the device signature hide the dialog: a failed login shows it again
            dlg.dataController("LoginComponent.hideLoginDialog(dlg,false);",dlg=dlg.js_widget,
                               subscribe_failed_login_msg=True)
            rpcmethod = self.login_doLogin    
        else:
            fb.dataController("""FIRE do_login;""",_fired='^do_login_check')
        
        fb.dateTextBox(value='^.workdate',lbl='!!Workdate',
                       hidden=not (doLogin or self.login_canSetWorkdate(self.avatar)))
        valid_token = False
        if gnrtoken:
            valid_token = self.db.table('sys.external_token').check_token(gnrtoken)
        hooks_start = len(fb.getNodes())
        self.callPackageHooks('rootenvForm',fb)
        with self.pageStore() as ps:
            ps.setItem('login_field_rpcs', collect_login_rpcs(fb.getNodes()[hooks_start:]))
            ps.setItem('login_rootenv_fields', form_value_keys(fb.getNodes()[start:]))
            ps.setItem('login_rootenv_derived', form_derived_values(fb.getNodes()[hooks_start:]))
        for flnode in fb.getNodes()[start:]:
            node_value = flnode.attr.get('value')
            if node_value:
                original_hidden = flnode.attr.get('hidden')
                if original_hidden:
                    flnode.attr['hidden'] = '==!_avatar || _hide || _orig_hide'
                    flnode.attr['_orig_hide'] = original_hidden
                else:
                    flnode.attr['hidden'] = '==!_avatar || _hide '
                flnode.attr['_avatar'] = '^gnr.avatar.user'
                flnode.attr['_hide'] = '%s?hidden' % node_value
        if gnrtoken or not closable_login:
            pane.dataController("""
                            var href = window.location.href;
                            if(window.location.search){
                                var urlParsed = parseURL(window.location.href);
                                objectExtract(urlParsed.params,'gnrtoken,new_window,custom_index');        
                                window.history.replaceState({},document.title,serializeURL(urlParsed));

                            }
                            if(new_password){
                                if(valid_token){
                                    newPasswordDialog.show();
                                }else{

                                    PUBLISH openLogin;
                                    setTimeout(function(){
                                            genro.publish('failed_login_msg',{message:invalid_token_message});
                                        },1000);
                                }
                                
                            }else if(!doLogin && !LoginComponent.hasVisibleFields(fb)){
                                PUBLISH confirmNewWindow;
                            }else{
                                PUBLISH openLogin;
                            }
                            
                            """,_onBuilt=True,
                            new_password=gnrtoken or False,loginDialog = dlg.js_widget,doLogin=doLogin,
                            valid_token = valid_token,invalid_token_message='!!Change password link expired',
                            newPasswordDialog = self.login_newPassword(pane,gnrtoken=gnrtoken,dlg_login=dlg).js_widget,
                            fb=fb)


        dlg.dataController("genro.dlg.floatingMessage(genro.src.getNode(),{message:message,messageType:'error',yRatio:0.4})",subscribe_failed_login_msg=True)

        pane.dataController("dlg_login.hide();dlg_cu.show();",dlg_login=dlg.js_widget,
                    dlg_cu=self.login_confirmUserDialog(pane,dlg).js_widget,subscribe_confirmUserDialog=True)

        pane.dataController("dlg_login.hide();dlg_otp.show();",dlg_login=dlg.js_widget,
                    dlg_otp=self.login_otpDialog(pane,dlg).js_widget,subscribe_getOtpDialog=True)

        pane.dataController("""
            LoginComponent.confirmAvatar(fb,rpcmethod,dlg,doLogin,error_msg,standAlonePage,
                                         {challenge:challenge_rpc,register:register_rpc})
        """,fb=fb,
            challenge_rpc=self.login_deviceChallenge,
            register_rpc=self.login_deviceRegister,
            _fired='^do_login',
            subscribe_confirmNewWindow=True,
            rpcmethod=rpcmethod,
            standAlonePage=self.pageOptions.get('standAlonePage'),
            error_msg='!!Invalid login',
            dlg=dlg.js_widget,
            doLogin=doLogin,
            _delay=1)  
        return dlg
        

    @public_method(sessionless=True)
    def login_doLogin(self, rootenv=None,login=None, **kwargs):
        waiting2fa = self.pageStore().getItem('waiting2fa')
        if waiting2fa:
            return {'error':'Waiting authentication code'}
        # Expiry also invalidates the avatar checked before a group choice or 2FA.
        external = self.login_externalChecked(login['user']) if login else False
        if not self.login_isChecked(login):
            return {'error':'Invalid login'}
        kwargs.pop('authenticate',None)
        kwargs.pop('guestName',None)
        page_store = self.pageStore()
        device = self.login_deviceChecked(login['user'])
        if not device and page_store.getItem('login_device_required'):
            return {'error':'!![en]This user must log in with GenroApp'}
        if (device and self.db.table('adm.user_device').loginMode() == 'signature') or self.login_ticketChecked(login['user']) \
                or external:
            kwargs['authenticate'] = False
        derived = page_store.getItem('login_rootenv_derived') or Bag()
        checked_rootenv = page_store.getItem('login_checked_rootenv') or Bag()
        sent_rootenv = rootenv
        rootenv = trusted_rootenv(self.rootenv, checked_rootenv, sent_rootenv,
                                  page_store.getItem('login_rootenv_fields'), constants=derived['constants'])
        self.login_setSelectedRootenv(rootenv, derived['selected'], checked_rootenv)
        client_only = client_only_keys(sent_rootenv, rootenv)
        if client_only:
            logger.warning("Login of %s: rootenv keys sent by the client and not kept: %s",
                           login['user'], ', '.join(client_only))
        self.doLogin(login=login,rootenv=rootenv,**kwargs)
        if login['error']:
            return dict(error=login['error'])
        if self.login_genroappDevice():
            # after doLogin: the onAuthenticating hooks may rewrite user_local_tags,
            # a password login included
            rootenv['user_local_tags'] = self.db.table('adm.user_device').connectionTags(
                                                rootenv['user_local_tags'], device=bool(device))
        rootenv['user'] = self.avatar.user
        rootenv['user_id'] = self.avatar.user_id
        rootenv['user_group_code'] = getattr(self.avatar,'group_code',None)
        rootenv['xgroup'] = getattr(self.avatar,'xgroup',None)
        rootenv['workdate'] = rootenv['workdate'] or self.workdate
        rootenv['login_date'] = date.today()
        self.login_enforceWorkdate(rootenv)
        rootenv['language'] = rootenv['language'] or self.language
        self.login_setChecked(None)
        self.login_setDevice(None)
        self.login_setTicket(None)
        self.login_setExternal(None)
        self.connectionStore().setItem('defaultRootenv',rootenv) #no need to be locked because it's just one set
        return self.login_newWindow(rootenv=rootenv)

    def login_setSelectedRootenv(self, rootenv, selected, checked_rootenv):
        for field in selected or []:
            chosen = rootenv[field['key']]
            if chosen == checked_rootenv[field['key']]:
                # as on the client: a choice the user left as the avatar check set it selects nothing
                continue
            tblobj = self.db.table(field['dbtable'])
            names = dict((column, column if column[:1] in ('$', '@') else '$%s' % column)
                         for column, target in field['columns'])
            readable = sorted(set(name for name in names.values() if tblobj.column(name) is not None))
            values = {}
            if readable and isinstance(chosen, (str, int)):
                row = tblobj.readColumns(columns=','.join(readable), chosen=chosen,
                                         where='$%s=:chosen' % (field['pkey'] or tblobj.pkey))
                values = dict(zip(readable, [row] if len(readable) == 1 else row))
            for column, target in field['columns']:
                rootenv[target] = values.get(names[column])

    @public_method(sessionless=True)
    def login_checkAvatar(self,password=None,user=None,group_code=None,serverTimeDelta=None,**kwargs):
        logger.info("Checking login for user: %s", user)
        result = Bag()
        self.login_setChecked(None)
        with self.pageStore() as ps:
            ps.setItem('confirm_user_id',None)
            ps.setItem('waiting2fa',None)
            ps.setItem('login_device_required',None)
        device_tbl = self.db.table('adm.user_device')
        device = self.login_deviceChecked(user)
        # a device signature of this page names the user: in mode signature it replaces the password;
        # so does a GenroApp ticket of this page, or the external login (oidc, passkeys...) it was built for
        authenticate = not ((device and device_tbl.loginMode() == 'signature') or self.login_ticketChecked(user)
                            or self.login_externalChecked(user))
        try:
            avatar = self.application.getAvatar(user, password=password,group_code=group_code,
                                                authenticate=authenticate)
            if not avatar:
                logger.error("Login failed for %s", user)
                return result
        except GnrRestrictedAccessException as e:
            logger.exception(e)
            return Bag(login_error_msg=e.description)
        status = getattr(avatar,'status',None)
        if not status:
            avatar.extra_kwargs['status'] = 'conf'
        if avatar.status == 'bann':
            logger.warning("Banned user %s refused", user)
            return Bag(avatar=Bag(dict(status='bann')))
        result['avatar'] = Bag(avatar.as_dict())
        if avatar.status != 'conf':
            if avatar.status in CONFIRMABLE_STATUSES:
                with self.pageStore() as ps:
                    ps.setItem('confirm_user_id',avatar.user_id)
            return result
        try:
            self.login_completeRootEnv(result,avatar=avatar,serverTimeDelta=serverTimeDelta)
        except GnrRestrictedAccessException as e:
            logger.exception(e)
            return Bag(login_error_msg=e.description)
        checked_rootenv = Bag(result['rootenv'])
        for key in ('user','user_id'):
            if checked_rootenv[key] is None:
                checked_rootenv[key] = getattr(avatar,key,None)
        self.login_setChecked(user,group_code,default_group_code=getattr(avatar,'group_code',None),
                              rootenv=checked_rootenv)
        result['avatar.login_groups'] = self.login_selectableGroups(avatar,result['rootenv.all_groups'])
        if not device and self.login_genroappDevice():
            registration = self.login_deviceRegistration(avatar)
            if registration == 'refused':
                self.login_setChecked(None)
                return Bag(login_error_msg='!![en]Log in with GenroApp from your registered computer')
            result['avatar.device_registration'] = registration
            if registration == 'required':
                with self.pageStore() as ps:
                    ps.setItem('login_device_required',True)
        if self.login_require2fa(avatar):
            result['waiting2fa'] = avatar.user_id
            with self.pageStore() as ps:
                ps.setItem('waiting2fa',avatar.user_id)
                ps.setItem('last_2fa_otp',avatar.last_2fa_otp)
        # we should send to logger other informations, like IP address
        # and browser/device id
        logger.info("User %s logged in", user)
        return result
    
    def login_genroappDevice(self):
        """The GenroApp device login is on: ``<experimental><login genroapp_device="true"/></experimental>``."""
        return self.application.experimentalFlag('login','genroapp_device')

    def login_checkGenroappDevice(self):
        if not self.login_genroappDevice():
            raise GnrException('GenroApp device login is not enabled')

    def login_deviceRegistration(self,avatar):
        """What a password login asks about this computer: ``offer`` its registration,
        ``required`` (a user who must use GenroApp and has no device yet) or ``refused``
        (a user who must use GenroApp and already has a device). None for a user that is not a
        user of the site database (``xml_auth``): no GenroApp for it, the password login goes on."""
        if not site_user(self.db, avatar.user_id):
            return None
        device_tbl = self.db.table('adm.user_device')
        if not device_tbl.deviceRequired(avatar.user_tags):
            return 'offer'
        if device_tbl.query(where='$user_id=:user_id AND $revoked IS NOT TRUE', user_id=avatar.user_id).count():
            return 'refused'
        return 'required'

    def login_deviceOrigin(self):
        return self.request.host_url.rstrip('/')

    def login_setDevice(self,user):
        with self.pageStore() as ps:
            ps.setItem('login_device',Bag(dict(user=user)) if user else None)

    def login_deviceChecked(self,user):
        """The device check of this page when it named ``user``."""
        device = self.pageStore().getItem('login_device')
        if device and user and device['user'] == user:
            return device

    def login_setTicket(self,user):
        with self.pageStore() as ps:
            ps.setItem('login_ticket',user)

    def login_ticketChecked(self,user):
        """True when a GenroApp ticket consumed by this page named ``user``."""
        ticket_user = self.pageStore().getItem('login_ticket')
        return bool(ticket_user and user and ticket_user == user)

    def login_claimExternalUser(self):
        """Move the user an external login (oidc, passkeys...) verified from the connection store
        to this page: only the login of this page skips the password for that user."""
        with self.connectionStore() as cs:
            proof = cs.getItem('external_verified_user')
            # A different dialog (e.g. password recovery) must leave a pending provider login alone.
            # A plain username has no expiry: any login dialog consumes it, so it cannot stay pending.
            if isinstance(proof, Bag) and proof['user'] != self.external_verified_user:
                proof = None
            elif proof:
                cs.setItem('external_verified_user',None)
        self.login_setExternal(proof)

    def login_setExternal(self,user):
        with self.pageStore() as ps:
            ps.setItem('login_external_user',user)

    def login_externalChecked(self, user, provider=None):
        """True when this page claimed the external login of ``user``, and of ``provider`` if given.

        Legacy providers pass a username. A named provider must supply an absolute deadline.
        Not a read-only check: an expired proof is cleared together with the checked avatar,
        so the pending login of the page has to start again."""
        proof = self.pageStore().getItem('login_external_user')
        if not isinstance(proof, Bag):
            return bool(provider is None and user and proof == user)
        if not user or proof['user'] != user:
            return False
        deadline = proof['deadline']
        if not proof['provider'] or not (isinstance(deadline, (int, float)) and deadline > time()):
            self.login_setExternal(None)
            self.login_setChecked(None)
            return False
        return provider is None or proof['provider'] == provider

    @public_method(sessionless=True)
    def login_ticketLogin(self,ticket=None):
        """Consume the GenroApp ticket of the URL: the user of the browser page that asked it
        is logged in here without the password. None for an unknown, used or expired ticket."""
        self.login_setTicket(None)
        if not connector_config(self.application):
            return None
        user = self.db.table('adm.genroapp_ticket').consume(ticket)
        self.db.commit()
        if not user:
            logger.warning("GenroApp ticket refused")
            return None
        self.login_setTicket(user)
        return Bag(dict(user=user))

    def login_popChallenge(self):
        with self.pageStore() as ps:
            challenge = ps.getItem('login_device_challenge')
            ps.setItem('login_device_challenge',None)
        return self.db.table('adm.user_device').validChallenge(challenge)

    @public_method(sessionless=True)
    def login_deviceChallenge(self):
        """A single use challenge for GenroApp to sign, kept in the page store."""
        self.login_checkGenroappDevice()
        challenge = self.db.table('adm.user_device').newChallenge()
        with self.pageStore() as ps:
            ps.setItem('login_device_challenge',challenge)
        return challenge['challenge']

    @public_method(sessionless=True)
    def login_deviceLogin(self,key_id=None,user=None,signature=None,connector_id=None):
        """Check the challenge signed by GenroApp: the user it names is the one of this login.
        ``connector_id`` is the site connector GenroApp holds: a revoked one is refused."""
        self.login_checkGenroappDevice()
        self.login_setDevice(None)
        challenge = self.login_popChallenge()
        if not challenge:
            return None
        device_tbl = self.db.table('adm.user_device')
        device = device_tbl.verifyLogin(origin=self.login_deviceOrigin(),user=user,challenge=challenge,
                                        key_id=key_id,signature=signature,connector_id=connector_id)
        if not device:
            logger.warning("Device login refused for user %s, key %s, connector %s", user, key_id, connector_id)
            return None
        self.db.commit()
        self.login_setDevice(user)
        return Bag(dict(user=user,mode=device_tbl.loginMode()))

    @public_method(sessionless=True)
    def login_deviceRegister(self,key_id=None,public_key=None,alg=None,device_name=None,platform=None,
                             verification=None,signature=None,connector_id=None):
        """Register the computer of the user this page checked, password and OTP included."""
        self.login_checkGenroappDevice()
        page_store = self.pageStore()
        checked = page_store.getItem('login_checked')
        checked_rootenv = page_store.getItem('login_checked_rootenv')
        if not checked or page_store.getItem('waiting2fa'):
            return None
        challenge = self.login_popChallenge()
        if not challenge:
            return None
        user = checked['user']
        if not site_user(self.db, checked_rootenv['user_id']):
            logger.warning("Device registration refused for user %s: not a user of the site database", user)
            return None
        record = self.db.table('adm.user_device').registerDevice(
                    user_id=checked_rootenv['user_id'],user=user,origin=self.login_deviceOrigin(),
                    challenge=challenge,key_id=key_id,public_key=public_key,alg=alg,
                    device_name=device_name,platform=platform,verification=verification,signature=signature,
                    connector_id=connector_id)
        if not record:
            logger.warning("Device registration refused for user %s, key %s, connector %s", user, key_id, connector_id)
            return None
        self.db.commit()
        self.login_setDevice(user)
        return True

    def login_setChecked(self,user,group_code=None,default_group_code=None,rootenv=None):
        checked = Bag(dict(user=user,group_code=group_code or None,
                           default_group_code=default_group_code or None)) if user else None
        with self.pageStore() as ps:
            ps.setItem('login_checked',checked)
            ps.setItem('login_checked_rootenv',Bag(rootenv) if user and rootenv is not None else None)

    def login_isChecked(self,login):
        checked = self.pageStore().getItem('login_checked')
        if not checked or not login or not login['user']:
            return False
        if checked['user']!=login['user']:
            return False
        group_code = login['group_code'] or None
        if checked['group_code']:
            return checked['group_code']==group_code
        # no group chosen at check time: the client then sends the avatar's default group
        return group_code in (None,checked['default_group_code'])

    def login_selectableGroups(self,avatar,all_groups):
        groups = Bag()
        if not all_groups:
            return groups
        where = '$code IN :all_groups'
        if avatar.extra_kwargs.get('secret_2fa') is None:
            where = f'{where} AND $require_2fa IS NOT TRUE'
        rows = self.db.table('adm.group').query(columns='$code,$description',where=where,
                                                all_groups=all_groups,order_by='$description').fetch()
        for i,r in enumerate(rows):
            groups.setItem(f'r_{i}',Bag(code=r['code'],description=r['description'] or r['code']))
        return groups

    def login_require2fa(self,avatar):
        service = self.getService('2fa')
        if not service:
            return False
        enabled = avatar.extra_kwargs.get('secret_2fa') 
        return enabled and not self.getService('2fa').saved2fa(avatar.user_id)
    
    def login_completeRootEnv(self,result,avatar=None,serverTimeDelta=None):
        data = Bag()
        data['serverTimeDelta'] = serverTimeDelta
        data['group_selector'] = False
        data['group_selector_mandatory'] = False
        if avatar.extra_kwargs.get('multi_group'):
            other_groups = self.db.table('adm.user').readColumns(columns='$other_groups',pkey=avatar.user_id)
            other_groups = [r for r in other_groups.split(',') if r] if other_groups else []
            data['all_groups'] = [avatar.main_group_code] if avatar.main_group_code else []
            if other_groups:
                data['all_groups'] = [avatar.main_group_code] + other_groups
                data['group_selector'] = True
                data['group_selector_mandatory'] = avatar.main_group_code is not None
        elif avatar.extra_kwargs.get('main_group_code'):
            data['all_groups'] = [avatar.main_group_code]
        self.callPackageHooks('onUserSelected',avatar,data)
        canBeChanged = self.login_canSetWorkdate(avatar)
        default_workdate = self.clientDatetime(serverTimeDelta=serverTimeDelta).date() if canBeChanged else date.today()
        data.setItem('workdate',default_workdate, hidden= not canBeChanged)
        result['rootenv'] = data
        return result

    def login_canSetWorkdate(self, avatar):
        return self.application.checkResourcePermission(self.pageAuthTags(method='workdate'), avatar.user_tags)

    def login_enforceWorkdate(self, rootenv):
        """The rootenv comes from the client: the capability is recomputed from the
        avatar and, without it, the workdate is the server's today whatever was sent."""
        can_set_workdate = self.login_canSetWorkdate(self.avatar)
        rootenv['can_set_workdate'] = can_set_workdate
        if not can_set_workdate:
            rootenv['workdate'] = date.today()
            rootenv['login_date'] = rootenv['workdate']
        rootenv['custom_workdate'] = rootenv['workdate'] != rootenv['login_date']

    def loginboxPars(self):
        return dict(_class='index_loginbox')

    def login_lostPassword(self,pane,dlg_login):
        dlg = pane.dialog(_class='lightboxDialog loginDialog')
        box = dlg.div(**self.loginboxPars())
        self.login_commonHeader(box,'!!Lost password')
        fb = box.div(_class='login_form_container').formlet(cols=1,onEnter='FIRE recover_password;',
                                datapath='lost_password',width='100%')
        fb.textbox(value='^.email',lbl='!!Email')
        fb.dataRpc(self.login_confirmNewPassword, _fired='^recover_password',_if='email',email='=.email',
                _onResult="""if(result=="ok"){
                    FIRE recover_password_ok;
                }else{
                    FIRE recover_password_err;
                }""",
                _onError="""
                    console.error('Password recovery error:', error);
                    FIRE recover_password_err;
                """)
        fb.dataController("""genro.dlg.floatingMessage(sn,{message:msg,messageType:'error',yRatio:.95})""",
                            msg='!!Missing user for this email or user not confirmed',_fired='^recover_password_err',sn=dlg)
        fb.dataController("""genro.dlg.floatingMessage(sn,{message:msg,yRatio:.95})""",
                            msg='!!Check your email for instruction',_fired='^recover_password_ok',sn=dlg)
        footer = self.login_commonFooter(box)
        footer.leftbox.lightButton('!!Login',action='FIRE back_login;',_class='login_option_btn')
        footer.rightbox.button('!!Recover',action='FIRE recover_password',_class='login_confirm_btn',focusOnTab=True)

        footer.dataController("dlg_lp.hide();dlg_login.show();",_fired='^back_login',
                        dlg_login=dlg_login.js_widget,dlg_lp=dlg.js_widget)
        return dlg

    def login_newPassword(self,pane,gnrtoken=None,dlg_login=None):
        dlg = pane.dialog(_class='lightboxDialog loginDialog',subscribe_closeNewPwd='this.widget.hide();',subscribe_openNewPwd='this.widget.show();')
        box = dlg.div(**self.loginboxPars())
        self.login_commonHeader(box,'!!New password')
        fb = box.div(_class='login_form_container').formlet(cols=1,onEnter='FIRE set_new_password;',
                                datapath='new_password',width='100%')
        if not gnrtoken:
            #change password by a logged user
            dlg.div(_class='dlg_closebtn',connect_onclick="genro.publish('closeNewPwd');")
            fb.passwordTextBox(value='^.current_password',lbl='!!Password')
        else:
            token_record = self.db.table('sys.external_token').record(id=gnrtoken, ignoreMissing=True).output('bag')
            record_user = self.db.table('adm.user').recordAs(token_record['parameters.userid'])
            if not record_user['username']:
                fb.textbox(value='^.newusername',lbl='!![en]Choose Username',
                           validate_notnull=True, validate_remote=self.login_checkNodupUsername)
            fb.data('.gnrtoken',gnrtoken)

        fb.passwordTextBox(value='^.password',lbl='!!New password',
                    validate_remote=self.login_validateNewPassword,validate_notnull=True)
        fb.passwordTextBox(value='^.password_confirm',lbl='!!Confirm password',
                    validate_call='return value==GET .password;',validate_call_message='!!Passwords must be equal',
                    validate_notnull=True)
        fb.dataRpc(self.login_changePassword,_fired='^set_new_password',
                    current_password='=.current_password',
                    newusername='=.newusername',
                    password='=.password',password_confirm='=.password_confirm',
                    _onCalling="""
                    if(!password){
                        genro.dlg.floatingMessage(_box,{message:_missing_password_error,messageType:'error',yRatio:.95})
                        return false;
                    }if(password!=password_confirm){
                        genro.dlg.floatingMessage(_box,{message:_different_password_error,messageType:'error',yRatio:.95})
                        return false;
                    }
                    """,
                    _box=box,
                    _missing_password_error="!![en]You must set a new password",
                    _different_password_error="!![en]Passwords must be equal",
                    gnrtoken=gnrtoken,_onResult="""if(result){
                        genro.dlg.floatingMessage(kwargs._box,{message:'Wrong password',messageType:'error',yRatio:.95});
                        return;
                    }
                    genro.publish("closeNewPwd");genro.publish("openLogin")""")
        footer = self.login_commonFooter(box)
        footer.rightbox.button('!!Send',action='FIRE set_new_password',_class='login_confirm_btn',disabled='^new_password.password?=!#v',focusOnTab=True)
        return dlg
    
    @public_method(sessionless=True)
    def login_checkNodupUsername(self,value=None,**kwargs):
        if not value:
            return Bag(dict(errorcode='Insert username'))
        if self.db.table('adm.user').checkDuplicate(username=value):
            return Bag(dict(errorcode=f'Existing username {value}'))
        return True

    @public_method(sessionless=True)
    def login_validateNewPassword(self,value=None,**kwargs):
        return self.db.table('adm.user').validateNewPassword(value,**kwargs)

    def login_otpDialog(self,pane,dlg_login=None):
        dlg = pane.dialog(_class='lightboxDialog loginDialog',datapath='otp_prompt')
        box = dlg.div(**self.loginboxPars())
        self.login_commonHeader(box,'!![en]OTP Validation')
        box.div('!![en]Set the secure code from your authentication app',
                padding='10px 10px 0px 10px',
                color='#777',font_style='italic',
                font_size='.9em',text_align='center')
        fb = box.div(_class='login_form_container').formlet(cols=1,onEnter='FIRE otp_confirm;',
                                datapath='new_password',width='100%')
        fb.textbox(value='^.otp_code',lbl='!![en]Code',font_size='1.2em',font_weight='bold')
        fb.checkbox(value='^.otp_remember',label='!![en]Remember this client')
        footer = self.login_commonFooter(box)
        #footer.leftbox.lightButton('!!Login',action="genro.publish('closeNewUser');genro.publish('openLogin');",_class='login_option_btn')
        footer.rightbox.button('!![en]Confirm',_class='login_confirm_btn',action='FIRE otp_confirm',focusOnTab=True)
        rpc = fb.dataRpc(self.login_checkOTPCode,
            _fired='^otp_confirm',
            otp_code='=.otp_code',
            otp_remember='=.otp_remember',
            _if='otp_code && otp_code.length==6',
            _else="genro.publish('failed_otp_msg',{'message':_msg});",
            _msg='!![en]Invalid code'
        )
        rpc.addCallback("""if(!result){
            genro.publish('failed_otp_msg',{'message':msg});
        }else{
            genro.setData('waiting2fa',false);
            dlg.hide();
            genro.publish('openLogin');
        }
        """,msg='!![en]Invalid code',dlg=dlg.js_widget)
        dlg.dataController("genro.dlg.floatingMessage(sn,{message:message,messageType:'error',yRatio:1.85})",subscribe_failed_otp_msg=True,sn=dlg)

        return dlg
    
    @public_method(sessionless=True)
    def login_checkOTPCode(self,otp_code=None,otp_remember=None):
        user_id = self.pageStore().getItem('waiting2fa')
        last_2fa_otp = self.pageStore().getItem('last_2fa_otp')
        if otp_code==last_2fa_otp:
            return False
        result = self.getService('2fa').verifyTOTP(user_id,otp=otp_code)
        if not result:
            return False
        with self.db.table('adm.user').recordToUpdate(user_id) as rec:
            rec['avatar_last_2fa_otp'] = otp_code
        self.db.commit()
        if otp_remember:
            self.getService('2fa').remember2fa(user_id)
        with self.pageStore() as ps:
            ps.setItem('waiting2fa',None)
            ps.setItem('last_2fa_otp',otp_code)
        return True



    def login_confirmUserDialog(self,pane,gnrtoken=None,dlg_login=None):
        dlg = pane.dialog(_class='lightboxDialog loginDialog')
        sc = dlg.stackContainer(**self.loginboxPars())
        box = sc.contentPane()
        confirmUserTitle = self.loginPreference('confirm_user_title') or '!!Confirm User'
        self.login_commonHeader(box,confirmUserTitle)
        self.login_commonHeader(sc.contentPane(),confirmUserTitle,self.loginPreference('check_email') or 'Please check your email')
        box.div(self.loginPreference('confirm_user_message'),padding='10px 10px 0px 10px',color='#777',font_style='italic',font_size='.9em',text_align='center')
        fb = box.div(_class='login_form_container').formlet(cols=1,onEnter='FIRE confirm_email;',
                                datapath='new_password',width='100%')
        fb.textbox(value='^.email',lbl='!!Email')
        fb.dataController("SET .email = avatar_email;",avatar_email='^gnr.avatar.email')
        fb.div(width='100%',position='relative').button('!!Send Email',action='FIRE confirm_email',position='absolute',right='-5px',top='8px',focusOnTab=True)
        fb.dataRpc(self.login_confirmUser,_fired='^confirm_email',email='=.email',
                    _if='email',
                    _onCalling='_sc.switchPage(1);',
                    _sc=sc.js_widget,
                    _else="genro.dlg.floatingMessage(_sn,{message:_error_msg,messageType:'error',yRatio:.95})",
                    _error_msg='!!Missing email',_sn=box)
        return dlg
        
        
    def login_newUser(self,pane,closable=False,**kwargs):
        dlg = pane.dialog(_class='lightboxDialog loginDialog',
                            subscribe_openNewUser='this.widget.show(); genro.formById("newUser_form").newrecord($1);',
                            subscribe_closeNewUser='this.widget.hide();')

        box = dlg.div(**self.loginboxPars())
        if closable:
            dlg.div(_class='dlg_closebtn',connect_onclick="genro.publish('closeNewUser')")
        self.login_commonHeader(box,'!!New User')
        form = box.boxForm(formId='newUser_form',store='memory',datapath='new_user',
                           formDatapath='.record')
        form.dataController("PUT creating_new_user = false;",_fired='^#FORM.controller.loaded')
        self.login_newUser_form(form)
        form.dataRpc(self.login_createNewUser,data='=#FORM.record',
                    _do='^creating_new_user',_if='_do && this.form.isValid()',
                    _else="genro.dlg.floatingMessage(_box,{message:_error_message,messageType:'error',yRatio:.95})",
                    _error_message='!!Missing data',
                    _box=box,
                    _onError="""
                    genro.dlg.floatingMessage(kwargs._box,{message:error,messageType:'error',yRatio:.95});
                    PUT creating_new_user = false;
                    """,
                    _onResult="""if(result.ok){
                        genro.publish('closeNewUser');
                        genro.dlg.floatingMessage(genro.src.getNode(),{message:result.ok,duration_out:6,
                            onClosedCb:'genro.pageReload();'});
                    }else if(result.error){
                        genro.dlg.floatingMessage(kwargs._box,{message:result.error,messageType:'error',yRatio:.95});
                    }
                    """,_lockScreen=True)
        footer = self.login_commonFooter(box)
        if not closable:
            footer.leftbox.lightButton('!!Login',action="genro.publish('closeNewUser');genro.publish('openLogin');",_class='login_option_btn')
        footer.rightbox.button('!!Send',action='SET creating_new_user = true;',_class='login_confirm_btn',focusOnTab=True)
        return dlg

    def login_newUserFields(self):
        return ('firstname','lastname','email','username')

    def login_newUser_form(self,form):
        fb = form.record.div(_class='login_form_container').formlet(cols=1,onEnter='SET creating_new_user = true;')
        fb.textbox(value='^.firstname',lbl='!!First name',validate_notnull=True,validate_case='c',validate_len='2:')
        fb.textbox(value='^.lastname',lbl='!!Last name',validate_notnull=True,validate_case='c',validate_len='2:')
        fb.textbox(value='^.email',lbl='!!Email',validate_notnull=True)
        fb.textbox(value='^.username',lbl='!!Username',validate_notnull=True,validate_remote=self.login_checkNodupUsername,validate_len='4:')

    @public_method(sessionless=True)
    def login_createNewUser(self,data=None,**kwargs):
        if not self.loginPreference('new_user'):
            return dict(error='!!New users are not allowed')
        if not data:
            return dict(error='!!Missing data')
        data = Bag(dict([(field,data[field]) for field in self.login_newUserFields()]))
        data['status'] = 'new'
        usertbl = self.db.table('adm.user')
        usertbl.insert(data)
        try:
            usertbl.sendInvitationEmail(user_record=data,html=True,**self._immediate_message_parameters())
        except Exception as e:
            return  dict(error='!!Error in user invitation')
        self.db.commit()
        return dict(ok=self.loginPreference('new_user_ok_message') or 'Check your email to confirm')

    def loginPreference(self,path=None):
        if not hasattr(self,'_loginPreference'):
            self._loginPreference = self.db.table('adm.user').loginPreference()
        if not path:
            return self._loginPreference
        return self._loginPreference[path]
    
    @public_method
    def login_newWindow(self, rootenv=None, **kwargs): 
        genroapp_device = self.login_genroappDevice()
        if genroapp_device:
            # the connection tags are the server's: the onAuthenticating hooks start from them,
            # never from the ones the client sends for a new window
            connection_tags = Bag(self.connectionStore().getItem('defaultRootenv'))['user_local_tags']
            rootenv['user_local_tags'] = connection_tags
        errdict = self.callPackageHooks('onAuthenticating',self.avatar,rootenv=rootenv)
        result = self.avatar.as_dict()
        err = [err for err in errdict.values() if err is not None]
        if genroapp_device:
            rootenv['user_local_tags'] = self.db.table('adm.user_device').restoreConnectionTags(
                                                rootenv['user_local_tags'], connection_tags)
        with self.pageStore() as ps:
            rootenv['new_window_context'] = True
            self.login_enforceWorkdate(rootenv)
            ps.setItem('rootenv',rootenv)
        self.db.workdate = rootenv['workdate']
        self.setInClientData('gnr.rootenv', rootenv)
        if err:
            return {'error' : ', '.join(err)}
        return result

    @public_method(sessionless=True)
    def login_confirmUser(self, email=None, **kwargs):
        user_id = self.pageStore().getItem('confirm_user_id')
        if not user_id:
            return 'err'
        usertbl = self.db.table('adm.user')
        recordBag = usertbl.record(pkey=user_id,for_update=True).output('bag')
        userid = recordBag['id']
        oldrec = Bag(recordBag)
        recordBag['email'] = email
        recordBag['status'] = 'wait'
        usertbl.update(recordBag,oldrec)
        recordBag['link'] = self.externalUrlToken(self.site.homepage, userid=userid,max_usages=1)
        recordBag['greetings'] = recordBag['firstname'] or recordBag['lastname']
        tpl_userconfirm_id = self.loginPreference('tpl_userconfirm_id')
        mailservice = self.getService('mail')
        if tpl_userconfirm_id:
            mailservice.sendUserTemplateMail(record_id=recordBag,template_id=tpl_userconfirm_id,
                                             language=recordBag['language'] or recordBag['locale'],
                                             html=True,**self._immediate_message_parameters())
        else:
            body = self.loginPreference('confirm_user_tpl') or 'Dear $greetings to confirm click $link'
            mailservice.sendmail_template(recordBag,to_address=email,
                                    body=body, subject=self.loginPreference('subject') or 'Confirm user',
                                    html=True,**self._immediate_message_parameters())
        self.db.commit()
        with self.pageStore() as ps:
            ps.setItem('confirm_user_id',None)
        return 'ok'

    @public_method(sessionless=True)
    def login_confirmNewPassword(self, email=None,username=None, **kwargs):
        usertbl = self.db.table('adm.user')
        if username:
            users = usertbl.query(columns='$id,$recover_pwd_email', where='$username = :u', u=username).fetch()
        else:
            users = usertbl.query(columns='$id,$recover_pwd_email', where='lower($recover_pwd_email) = lower(:e)',
                                  e=(email or '').strip()).fetch()
        if not users:
            return 'err'
        mailservice = self.getService('mail')
        tpl_new_password_id = self.loginPreference('tpl_new_password_id')
        for u in users:
            userid = u['id']
            recordBag = usertbl.record(userid).output('bag')
            if recordBag['status']!='conf':
                return 'err'
            to_address = u['recover_pwd_email']
            if not to_address:
                return 'err'
            recordBag['link'] = self.externalUrlToken(self.site.homepage, userid=recordBag['id'],max_usages=1)
            recordBag['greetings'] = recordBag['firstname'] or recordBag['lastname']
            body = self.loginPreference('confirm_password_tpl') or 'Dear $greetings set your password $link'
            try:
                if tpl_new_password_id:
                    mailservice.sendUserTemplateMail(record_id=recordBag,template_id=tpl_new_password_id,
                                                     language=recordBag['language'] or recordBag['locale'],
                                                     html=True,**self._immediate_message_parameters())
                else:
                    mailservice.sendmail_template(recordBag,to_address=to_address,
                                            body=body, subject=self.loginPreference('confirm_password_subject') or 'Password recovery',
                                            html=True,**self._immediate_message_parameters())
                self.db.commit()
            except Exception as e:
                logger.error("Failed to send password recovery email to %s: %s", to_address, str(e))
                return 'err'

        return 'ok'
            #self.sendMailTemplate('confirm_new_pwd.xml', recordBag['email'], recordBag)

    @public_method(sessionless=True)
    def login_changePassword(self,password=None,gnrtoken=None,current_password=None,newusername=None,**kwargs):
        if gnrtoken:
            method,args,kwargs,user_id = self.db.table('sys.external_token').use_token(gnrtoken)
            if not kwargs:
                return
            userid = kwargs.get('userid')
        else:
            if self.avatar and self.login_checkPwd(self.avatar.user,password=current_password):
                userid = self.avatar.user_id
            else:
                return 'Wrong password'
        if userid:
            updater = dict(status='conf',md5pwd=password)
            if newusername:
                updater['username'] = newusername
            self.db.table('adm.user').batchUpdate(updater,_pkeys=userid)
            self.db.commit()


    @struct_method
    def login_screenLockDialog(self,pane):
        dlg = pane.dialog(_class='lightboxDialog loginDialog',subscribe_screenlock="this.widget.show();this.setRelativeData('.password',null);",datapath='_screenlock')
        box = dlg.div(**self.loginboxPars())
        box.div(text_align='center',_class='login_logo').cover_logo()

        wtitle = '!!Screenlock'
        box.div(wtitle,_class='index_logintitle')  
        box.div('!!Insert password',text_align='center',font_size='.9em',font_style='italic')
        fb = box.div(_class='login_form_container').formlet(cols=1,onEnter='FIRE .checkPwd;',
                                width='100%')
        fb.passwordTextBox(value='^.password',lbl='!!Password')
        btn=fb.div(width='100%',position='relative').button('!!Enter',action='FIRE .checkPwd;this.widget.setAttribute("disabled",true);',position='absolute',right='-5px',top='8px',focusOnTab=True)
        box.div().slotBar('*,messageBox,*',messageBox_subscribeTo='failed_screenout',height='18px',width='100%',tdl_width='6em')
        fb.dataRpc('.result',self.login_checkPwd,password='=.password',user='=gnr.avatar.user',_fired='^.checkPwd')
        fb.dataController("""if(!authResult){
                                genro.publish('failed_screenout',{'message':error_msg});
                            }else{
                                dlg.hide();
                            }
                            btn.setAttribute('disabled',false);
                            
                            """,authResult='^.result',btn=btn,dlg=dlg.js_widget,error_msg='!!Wrong password')

    @public_method
    def login_checkPwd(self,user=None,password=None):
        validpwd = self.application.getAvatar(user, password=password,authenticate=True)
        if not validpwd:
            return False
        return True


    def _immediate_message_parameters(self):
        email_package = self.db.package('email')
        if email_package and email_package.getMailProxy(raise_if_missing=False):
            return dict()
        return dict(async_=False, scheduler=False)

