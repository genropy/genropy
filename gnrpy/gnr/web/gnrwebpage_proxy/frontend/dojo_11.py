#!/usr/bin/env pythonw
# -*- coding: utf-8 -*-
#
#  dojo_11.py
#
#  Created by Giovanni Porcari on 2007-03-24.
#  Copyright (c) 2007 Softwell. All rights reserved.

# --------------------------- GnrWebPage subclass ---------------------------
from gnr.web.gnrjsassets import bag_javascript_files
from gnr.web.gnrwebpage_proxy.frontend.dojo_base import GnrBaseDojoFrontend
from gnr.web.gnrwebstruct import  GnrDomSrc_dojo_11

class GnrWebFrontend(GnrBaseDojoFrontend):
    version = 'd11'
    domSrcFactory = GnrDomSrc_dojo_11

    def css_frontend(self, theme=None):
        theme = theme or self.theme
        return ['dojo/resources/dojo.css',
                'dijit/themes/dijit.css',
                'dojox/widget/ColorPicker/ColorPicker.css',
                'dojox/grid/_grid/Grid.css',
                f'dojox/grid/_grid/{theme}Grid.css'
        ]

    def gnrjs_frontend(self):
        return bag_javascript_files(self.page) + ['gnrdomsource','gnrlang', 'gnrstores',
                'genro','genro_patch','genro_rpc','genro_wdg', 'genro_src',
                'genro_widgets','genro_tree','genro_grid','genro_components','genro_frm',
                'genro_dev','genro_dlg','genro_toast','genro_speech','genro_dom','genro_extra','genro_editors','genro_google','genro_mobile','genro_cordova','genro_genroapp','gnrwebsocket','gnrsharedobjects']

    def css_genro_frontend(self):
        return {'all': ['gnr_dojotheme/gnr_dojotheme', 'gnrbase'], 'print': ['gnrprint']}

    def dojo_release_imports(self):
        return ['dojo_release.js']
