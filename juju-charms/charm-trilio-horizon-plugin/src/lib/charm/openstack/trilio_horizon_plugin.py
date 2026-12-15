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
import os
import subprocess

import charmhelpers.contrib.openstack.utils as os_utils
import charmhelpers.core.hookenv as hookenv

import charms_openstack.charm
import charms_openstack.plugins

charms_openstack.plugins.trilio.make_trilio_handlers()

HORIZON_PATH = "/usr/share/openstack-dashboard"
MANAGE_PY = os.path.join(HORIZON_PATH, "manage.py")


class TrilioHorizonPluginBase(
    charms_openstack.plugins.TrilioVaultSubordinateCharm
):

    abstract_class = True

    service_name = name = "trilio-horizon-plugin"
    required_relations = []

    # Setting an empty source_config_key activates special handling of release
    # selection suitable for subordinate charms
    source_config_key = ''

    # Use openstack-dashboard package to drive OpenStack Release versioning.
    os_release_pkg = "openstack-dashboard"
    package_codenames = os_utils.PACKAGE_CODENAMES

    @classmethod
    def trilio_version_package(cls):
        return 'python3-tvault-horizon-plugin'

    def trilio_encryption_supported(self):
        return False

    def installed_package_versions(self):
        versions = []
        for package in self.packages:
            try:
                output = subprocess.check_output(
                    ["dpkg-query", "-W",
                     "-f=${db:Status-Status} ${Version}", package],
                    stderr=subprocess.DEVNULL,
                    universal_newlines=True)
            except (subprocess.CalledProcessError, OSError):
                output = ""
            status, _, version = output.strip().partition(" ")
            if status != "installed":
                version = ""
            versions.append("{}={}".format(package, version))
        return ",".join(versions)

    def local_settings(self):
        settings = (
            "TRILIO_ENCRYPTION_SUPPORT = {}\n"
            "OPENSTACK_ENCRYPTION_SUPPORT = {}\n"
            "TRILIO_HORIZON_PLUGIN_PACKAGES = \"{}\"").format(
                self.trilio_encryption_supported(),
                self.config['openstack-encryption-support'],
                self.installed_package_versions())
        return settings

    def publish_local_settings(self):
        for rid in hookenv.relation_ids("dashboard-plugin"):
            hookenv.relation_set(
                relation_id=rid,
                relation_settings={
                    "local-settings": json.dumps(self.local_settings())})


class TrilioHorizonPluginCharmQueens41(TrilioHorizonPluginBase):

    release = "queens"
    trilio_release = "4.1"
    packages = ["python-workloadmgrclient", "tvault-horizon-plugin"]


class TrilioHorizonPluginCharmQueens42(TrilioHorizonPluginBase):

    release = "queens"
    trilio_release = "4.2"
    packages = ["python-workloadmgrclient", "tvault-horizon-plugin"]

    def trilio_encryption_supported(self):
        return True


class TrilioHorizonPluginCharmRocky41(TrilioHorizonPluginCharmQueens41):

    release = "rocky"
    trilio_release = "4.1"
    packages = ["python3-workloadmgrclient", "python3-tvault-horizon-plugin"]


class TrilioHorizonPluginCharmRocky42(TrilioHorizonPluginCharmQueens42):

    release = "rocky"
    trilio_release = "4.2"
    packages = ["python3-workloadmgrclient", "python3-tvault-horizon-plugin"]
