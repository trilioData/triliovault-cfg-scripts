# Copyright 2020 Canonical Ltd
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#  http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


import json
import subprocess

import charm.openstack.trilio_horizon_plugin as trilio_horizon
import charms_openstack.test_utils as test_utils


class Helper(test_utils.PatchHelper):
    def setUp(self):
        super().setUp()
        self.patch_release(
            trilio_horizon.TrilioHorizonPluginCharmQueens42.release)
        self.patch_release(
            trilio_horizon.TrilioHorizonPluginCharmRocky42.release)


class TestTrilioHorizonCharm(Helper):

    def test_packages_queens(self):
        dm_charm = trilio_horizon.TrilioHorizonPluginCharmQueens42()
        self.assertEqual(
            dm_charm.packages,
            ["python-workloadmgrclient", "tvault-horizon-plugin"],
        )

    def test_packages_rocky(self):
        dm_charm = trilio_horizon.TrilioHorizonPluginCharmRocky42()
        self.assertEqual(
            dm_charm.packages,
            ["python3-workloadmgrclient", "python3-tvault-horizon-plugin"],
        )

    def test_installed_package_versions(self):
        self.patch_object(trilio_horizon.subprocess, "check_output")
        self.check_output.side_effect = [
            "installed 6.3.0.1",
            "installed 6.3.0.2",
        ]
        hp_charm = trilio_horizon.TrilioHorizonPluginCharmRocky42()
        self.assertEqual(
            hp_charm.installed_package_versions(),
            "python3-workloadmgrclient=6.3.0.1,"
            "python3-tvault-horizon-plugin=6.3.0.2",
        )
        self.check_output.assert_any_call(
            ["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}",
             "python3-tvault-horizon-plugin"],
            stderr=trilio_horizon.subprocess.DEVNULL,
            universal_newlines=True)

    def test_installed_package_versions_not_installed(self):
        self.patch_object(trilio_horizon.subprocess, "check_output")
        self.check_output.side_effect = [
            subprocess.CalledProcessError(1, "dpkg-query"),
            "config-files 6.1.1.10",
        ]
        hp_charm = trilio_horizon.TrilioHorizonPluginCharmRocky42()
        self.assertEqual(
            hp_charm.installed_package_versions(),
            "python3-workloadmgrclient=,python3-tvault-horizon-plugin=",
        )

    def test_local_settings_changes_with_package_version(self):
        hp_charm = trilio_horizon.TrilioHorizonPluginCharmRocky42()
        hp_charm.config = {"openstack-encryption-support": False}
        self.patch_object(hp_charm, "installed_package_versions")
        self.installed_package_versions.return_value = (
            "python3-tvault-horizon-plugin=6.1.1.10")
        old_settings = hp_charm.local_settings()
        self.installed_package_versions.return_value = (
            "python3-tvault-horizon-plugin=6.3.0.1")
        new_settings = hp_charm.local_settings()
        self.assertNotEqual(old_settings, new_settings)
        self.assertEqual(
            new_settings,
            "TRILIO_ENCRYPTION_SUPPORT = True\n"
            "OPENSTACK_ENCRYPTION_SUPPORT = False\n"
            "TRILIO_HORIZON_PLUGIN_PACKAGES = "
            "\"python3-tvault-horizon-plugin=6.3.0.1\"",
        )

    def test_publish_local_settings(self):
        self.patch_object(trilio_horizon.hookenv, "relation_ids")
        self.patch_object(trilio_horizon.hookenv, "relation_set")
        self.relation_ids.return_value = ["dashboard-plugin:7"]
        hp_charm = trilio_horizon.TrilioHorizonPluginCharmRocky42()
        self.patch_object(hp_charm, "local_settings")
        self.local_settings.return_value = "SETTING = 1"
        hp_charm.publish_local_settings()
        self.relation_ids.assert_called_once_with("dashboard-plugin")
        self.relation_set.assert_called_once_with(
            relation_id="dashboard-plugin:7",
            relation_settings={"local-settings": json.dumps("SETTING = 1")})
