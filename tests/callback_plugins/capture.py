"""Capture global set_stats artifacts for isolated local stage tests only."""
import json
import os
from ansible.plugins.callback import CallbackBase

class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = 'aggregate'
    CALLBACK_NAME = 'capture'
    CALLBACK_NEEDS_ENABLED = True

    def v2_playbook_on_stats(self, stats):
        target = os.environ.get('DEMO_TEST_ARTIFACTS')
        if target:
            with open(target, 'w') as stream:
                json.dump(stats.custom.get('_run', {}), stream)
