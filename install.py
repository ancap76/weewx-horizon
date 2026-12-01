#
#    Copyright (c) 2026 Matt (ancap76)
#
#    See the file LICENSE for your full rights.
#
"""Installer for the Horizon skin.

    weectl extension install https://github.com/ancap76/weewx-horizon/archive/refs/heads/main.zip
"""

from weecfg.extension import ExtensionInstaller

VERSION = "1.1.0"


def loader():
    return HorizonInstaller()


class HorizonInstaller(ExtensionInstaller):
    def __init__(self):
        super().__init__(
            version=VERSION,
            name='horizon',
            description='Horizon: a one-page dashboard with a time-of-day sky hero and every '
                        'measure on a coloured scale.',
            author='Matt (ancap76)',
            author_email='',
            restful_services='user.horizon_fetch.HorizonFetch',
            config={
                'StdReport': {
                    'Horizon': {
                        'skin': 'Horizon',
                        'HTML_ROOT': 'horizon',
                        'enable': 'true',
                    },
                },
                'HorizonFetch': {
                    'enable': 'true',
                    'forecast_interval': '3600',
                    'airquality_interval': '3600',
                    'quake_interval': '900',
                    'quake_mode': 'latest',
                    'quake_min_magnitude': '2.5',
                    'pollen_api_key': '',
                },
            },
            files=[
                ('bin/user', ['bin/user/horizon.py', 'bin/user/horizon_fetch.py']),
                ('skins/Horizon', ['skins/Horizon/skin.conf',
                                   'skins/Horizon/index.html.tmpl',
                                   'skins/Horizon/data.json.tmpl',
                                   'skins/Horizon/horizon.css',
                                   'skins/Horizon/horizon.js']),
                ('skins/Horizon/fonts', ['skins/Horizon/fonts/Geist-Variable.woff2',
                                         'skins/Horizon/fonts/GeistMono-Variable.woff2',
                                         'skins/Horizon/fonts/OFL.txt']),
            ],
        )
