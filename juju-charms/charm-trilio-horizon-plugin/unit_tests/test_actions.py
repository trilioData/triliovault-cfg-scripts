import sys

import mock

sys.modules.setdefault("charms.layer", mock.MagicMock())
sys.path.append("src/actions")

import actions  # noqa: E402
import charms_openstack.test_utils as test_utils  # noqa: E402


class TestUpdateTrilioAction(test_utils.PatchHelper):

    def test_update_trilio_publishes_after_upgrade(self):
        charm_instance = mock.MagicMock()
        self.patch_object(
            actions.charms_openstack.charm, "provide_charm_instance")
        self.provide_charm_instance.return_value.__enter__.return_value = (
            charm_instance)
        actions.update_trilio([])
        self.assertEqual(
            charm_instance.method_calls,
            [mock.call.run_trilio_upgrade([]),
             mock.call.publish_local_settings(),
             mock.call._assess_status()])

    def test_main_dispatches_update_trilio_by_file_name(self):
        update_trilio = mock.MagicMock()
        with mock.patch.dict(
                actions.ACTIONS, {"update-trilio": update_trilio}):
            actions.main(["/var/lib/juju/charm/actions/update-trilio"])
        update_trilio.assert_called_once_with(
            ["/var/lib/juju/charm/actions/update-trilio"])
