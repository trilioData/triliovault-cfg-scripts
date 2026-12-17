[DEFAULT]
api_paste_config = /etc/triliovault-wlm/api-paste.ini
enabled_backends = ""
api_workers = 4
cloud_admin_role = admin
compute_driver = libvirt.LibvirtDriver
config_status = configured
glance_api_version = 2
global_job_scheduler_override = false
helper_command = sudo /usr/bin/workloadmgr-rootwrap /etc/triliovault-wlm/rootwrap.conf privsep-helper 
keystone_auth_version = 3
log_config_append = /etc/triliovault-wlm/wlm_logging.conf
max_wait_for_upload = {{ .Values.common.max_wait_for_upload | default 48 }}
neutron_api_insecure = false
fail_on_qga_freeze_failure = {{ .Values.common.fail_on_qga_freeze_failure }}
{{- $wlmConfOverrides := (.Values.workloadmgr | default dict).confOverrides | default dict }}
{{- $wlmConfDefault := get $wlmConfOverrides "DEFAULT" | default dict }}
{{- $s3DeleteParallelRequests := "4" }}
{{- if hasKey $wlmConfDefault "s3_delete_parallel_requests" }}
{{- $s3DeleteParallelRequests = toString (get $wlmConfDefault "s3_delete_parallel_requests") }}
{{- end }}
{{- if not (and (regexMatch "^[0-9]+$" $s3DeleteParallelRequests) (ge (atoi $s3DeleteParallelRequests) 1) (le (atoi $s3DeleteParallelRequests) 16)) }}
{{- fail (printf "workloadmgr.confOverrides.DEFAULT.s3_delete_parallel_requests must be an integer between 1 and 16, got %s" $s3DeleteParallelRequests) }}
{{- end }}
s3_delete_parallel_requests = {{ $s3DeleteParallelRequests }}

osapi_workloads_listen_port = 8780
region_name_for_services = "{{ .Values.keystone.common.region_name }}"
rootwrap_config = /etc/triliovault-wlm/rootwrap.conf
state_path = /opt/stack/data/workloadmgr
taskflow_max_cache_size = 1024
trustee_role  = {{ .Values.common.trustee_role }}
use_syslog = false
vault_data_directory = {{ .Values.common.vault_data_dir }}
vault_data_directory_old = /var/triliovault
progress_tracking_update_interval = {{ .Values.common.progress_tracking_update_interval | default 1200 }}

workloads_workers = 4

[alembic]
script_location = /usr/share/workloadmgr/migrate_repo
version_locations = /usr/share/workloadmgr/migrate_repo/versions
[barbican]
encryption_support = true
[clients]
client_retry_limit = 3
endpoint_type  = internal
cafile = /etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem
[filesearch]
process_timeout = 300
[global_job_scheduler]
misfire_grace_time = 600

[keystone_authtoken]
auth_url = {{ .Values.keystone.common.auth_url }}
{{- $auth_url := .Values.keystone.common.auth_url | trimSuffix "/" }}
www_authenticate_uri = {{ $auth_url }}/v3

admin_tenant_name = {{ .Values.keystone.common.service_project_name }}
admin_user = {{ .Values.keystone.wlm_api.user }}
auth_plugin = password
auth_type = password
auth_version = v3
{{- if .Values.keystone.common.is_self_signed_ssl_cert }}
cafile = /etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem
{{- else }}
cafile = 
{{- end }}
project_name = {{ .Values.keystone.common.service_project_name }}
region_name = {{ .Values.keystone.common.region_name }}
service_token_roles_required = true
signing_dir = /var/cache/workloadmgr
username = {{ .Values.keystone.wlm_api.user }}
memcached_servers = {{ .Values.common.memcached_servers }}

[s3fuse_sys_admin]
helper_command = sudo /usr/bin/workloadmgr-rootwrap /etc/triliovault-wlm/rootwrap.conf privsep-helper

[oslo_messaging_rabbit]
ssl = {{ .Values.rabbitmq.common.ssl }}
ssl_ca_file = /etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem
rabbit_quorum_queue = {{ .Values.rabbitmq.common.rabbit_quorum_queue }}
rabbit_transient_quorum_queue = {{ .Values.rabbitmq.common.rabbit_transient_quorum_queue }}
amqp_durable_queues = {{ .Values.rabbitmq.common.amqp_durable_queues }}
heartbeat_in_pthread = true

