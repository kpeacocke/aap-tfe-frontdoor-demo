import importlib.util
from pathlib import Path
import pytest
import sys
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('run_demo',ROOT/'scripts/run_demo.py')
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
sys.path.insert(0,str(ROOT/'library'))
from ec2_contract import validate


def test_env_is_literal_and_existing_environment_wins(tmp_path):
    env_file=tmp_path/'.env';marker=tmp_path/'executed'
    env_file.write_text(f"TFE_TOKEN='$(touch {marker})'\nAWS_REGION=us-east-1\n")
    env={'AWS_REGION':'us-east-2'}
    launcher.load_env(env_file,env)
    assert env['TFE_TOKEN']==f'$(touch {marker})'
    assert env['AWS_REGION']=='us-east-2'
    assert not marker.exists()


def test_bad_env_rejected_without_echoing_secret(tmp_path):
    env_file=tmp_path/'.env';env_file.write_text('TFE_TOKEN="secret-value\n')
    with pytest.raises(ValueError) as error:launcher.load_env(env_file,{})
    assert 'secret-value' not in str(error.value)


@pytest.mark.parametrize('field,value',[('simulated',True),('account_id','999999999999'),('region','us-east-2'),('instance_id','MOCK-id'),('owner','foreign')])
def test_live_contract_rejects_wrong_identity(field,value):
    request={'request_id':'REQ-TEST','hostname':'demo-web','owner':'demo'}
    output=dict(request,instance_id='i-0123456789abcdef0',private_ip='10.0.0.1',simulated=False,account_id='123456789012',region='us-east-1')
    output[field]=value
    with pytest.raises(ValueError):validate(request,output,'aws','123456789012','us-east-1')


def test_live_contract_accepts_owned_real_instance():
    request={'request_id':'REQ-TEST','hostname':'demo-web','owner':'demo'}
    output=dict(request,instance_id='i-0123456789abcdef0',private_ip='10.0.0.1',simulated=False,account_id='123456789012',region='us-east-1')
    assert validate(request,output,'aws','123456789012','us-east-1')==output


def test_mock_mode_does_not_call_aws(monkeypatch):
    env={'EC2_MODE':'mock','AAP_HOST':'https://aap.example.com','TFE_ORGANISATION':'demo',
         'DEMO_SCM_URL':'https://github.com/example/demo.git','DEMO_SCM_REVISION':'a'*40,
         'AAP_EXECUTION_ENVIRONMENT':'demo-ee'}
    def no_aws(*args):raise AssertionError('AWS called in mock mode')
    monkeypatch.setattr(launcher,'aws',no_aws)
    assert launcher.configuration(env,{'owner_id':'owner'})['provider']=='no-cloud'


def test_aap_password_login_creates_and_revokes_token_even_on_failure(monkeypatch):
    calls=[]
    def fake_api(origin,path,token=None,data=None,**kwargs):
        calls.append((path,token,data,kwargs))
        if path.endswith('/tokens/'):
            return {'id':42,'token':'temporary-secret'}
    monkeypatch.setattr(launcher,'api',fake_api)
    env={'CONTROLLER_USERNAME':'admin','CONTROLLER_PASSWORD':'password-secret'}
    cfg={'aap':{'host':'https://aap.example.com','api_prefix':'/api/controller/'}}
    with pytest.raises(RuntimeError):
        with launcher.aap_login(cfg,env):
            assert env['CONTROLLER_OAUTH_TOKEN']=='temporary-secret'
            raise RuntimeError('failed bootstrap')
    assert calls[0][0]=='/api/gateway/v1/tokens/'
    assert calls[0][3]['basic']==('admin','password-secret')
    assert calls[-1][0]=='/api/gateway/v1/tokens/42/'
    assert calls[-1][3]['method']=='DELETE'
    assert 'CONTROLLER_OAUTH_TOKEN' not in env


def test_aap_preflight_does_not_create_token(monkeypatch):
    calls=[]
    monkeypatch.setattr(launcher,'api',lambda *a,**kw:calls.append((a,kw)))
    cfg={'aap':{'host':'https://aap.example.com','api_prefix':'/api/'}}
    env={'CONTROLLER_USERNAME':'admin','CONTROLLER_PASSWORD':'secret'}
    with launcher.aap_login(cfg,env,check=True):pass
    assert len(calls)==1
    assert calls[0][0][1]=='/api/v2/me/'
    assert 'data' not in calls[0][1]
    assert 'CONTROLLER_OAUTH_TOKEN' not in env


def test_existing_aap_token_is_never_created_or_revoked(monkeypatch):
    def unexpected(*a,**kw):raise AssertionError('Token lifecycle API called')
    monkeypatch.setattr(launcher,'api',unexpected)
    env={'CONTROLLER_OAUTH_TOKEN':'existing'}
    with launcher.aap_login({},env):pass
    assert env['CONTROLLER_OAUTH_TOKEN']=='existing'


def test_token_revocation_failure_warns_without_secrets(monkeypatch,capsys):
    def fake_api(origin,path,token=None,data=None,**kw):
        if kw.get('method')=='DELETE':raise ValueError('sensitive-detail')
        return {'id':7,'token':'token-secret'}
    monkeypatch.setattr(launcher,'api',fake_api)
    env={'CONTROLLER_USERNAME':'admin','CONTROLLER_PASSWORD':'password-secret'}
    cfg={'aap':{'host':'https://aap.example.com','api_prefix':'/api/'}}
    with launcher.aap_login(cfg,env):pass
    err=capsys.readouterr().err
    assert 'token 7' in err
    assert 'secret' not in err and 'sensitive-detail' not in err
    assert 'CONTROLLER_OAUTH_TOKEN' not in env


def test_source_settings_uses_checkout_without_env(monkeypatch,tmp_path):
    import subprocess
    def git(*args):
        return subprocess.run(['git',*args],cwd=tmp_path,check=True,capture_output=True,text=True).stdout.strip()
    git('init')
    git('config','user.email','test@example.invalid')
    git('config','user.name','Test')
    (tmp_path/'README.md').write_text('demo')
    git('add','README.md');git('commit','-m','test')
    git('remote','add','origin','https://github.com/example/demo.git')
    assert launcher.source_settings({},tmp_path)==('https://github.com/example/demo.git',git('rev-parse','HEAD'))
    (tmp_path/'README.md').write_text('unpublished change')
    with pytest.raises(ValueError,match='unpublished changes'):
        launcher.source_settings({},tmp_path)


def test_source_settings_uses_release_manifest_without_git(tmp_path):
    import json
    (tmp_path/'config').mkdir()
    (tmp_path/'config/package.json').write_text(json.dumps({'scm_url':'https://github.com/example/demo.git','scm_revision':'b'*40}))
    assert launcher.source_settings({},tmp_path)==('https://github.com/example/demo.git','b'*40)
    assert launcher.source_settings({'DEMO_SCM_REVISION':'c'*40},tmp_path)[1]=='c'*40


def test_source_settings_reports_packaging_not_missing_credentials(tmp_path):
    with pytest.raises(ValueError,match='publication is incomplete'):
        launcher.source_settings({},tmp_path)


def test_source_settings_rejects_embedded_git_password(tmp_path):
    with pytest.raises(ValueError,match='without embedded credentials'):
        launcher.source_settings({'DEMO_SCM_URL':'https://user:secret@github.com/example/demo.git','DEMO_SCM_REVISION':'a'*40},tmp_path)


def aws_launcher_env():
    return {'AAP_HOST':'https://aap.example.com','TFE_ORGANISATION':'demo',
            'DEMO_SCM_URL':'https://github.com/example/demo.git','DEMO_SCM_REVISION':'a'*40,
            'AAP_EXECUTION_ENVIRONMENT':'demo-ee','AWS_ACCESS_KEY_ID':'test-key',
            'AWS_SECRET_ACCESS_KEY':'test-secret','AWS_AMI_ID':'ami-0123456789abcdef0'}


def test_aws_without_default_vpc_uses_managed_network(monkeypatch):
    calls=[]
    def fake_aws(env,*args):
        calls.append(args)
        if args==('sts','get-caller-identity'):return {'Account':'123456789012'}
        if args[1]=='describe-instance-type-offerings':return {'InstanceTypeOfferings':[{'Location':'us-east-1a'}]}
        if args[1]=='describe-availability-zones':return {'AvailabilityZones':[{'ZoneName':'us-east-1a','State':'available'}]}
        raise AssertionError('No existing network discovery should be needed: '+str(args))
    monkeypatch.setattr(launcher,'aws',fake_aws)
    cfg=launcher.configuration(aws_launcher_env(),{'owner_id':'12345678-1234-1234-1234-123456789012'})
    assert cfg['aws']['create_network']=='true'
    assert cfg['aws']['subnet_id']==cfg['aws']['security_group_id']==''
    from demo_contract import validate_config
    validate_config(cfg)
    assert all(call[1] not in ['describe-subnets','describe-security-groups'] for call in calls)
    assert cfg['aws']['availability_zone']=='us-east-1a'


def test_explicit_network_is_reused_and_vpc_match_checked(monkeypatch):
    env=aws_launcher_env();env.update(AWS_SUBNET_ID='subnet-123abc',AWS_SECURITY_GROUP_ID='sg-123abc')
    def fake_aws(env,*args):
        if args[0]=='sts':return {'Account':'123456789012'}
        if args[1]=='describe-subnets':return {'Subnets':[{'VpcId':'vpc-123','AvailabilityZone':'us-east-1a'}]}
        if args[1]=='describe-instance-type-offerings':return {'InstanceTypeOfferings':[{'Location':'us-east-1a'}]}
        if args[1]=='describe-availability-zones':return {'AvailabilityZones':[{'ZoneName':'us-east-1a','State':'available'}]}
        return {'SecurityGroups':[{'VpcId':'vpc-123'}]}
    monkeypatch.setattr(launcher,'aws',fake_aws)
    cfg=launcher.configuration(env,{'owner_id':'12345678-1234-1234-1234-123456789012'})
    assert cfg['aws']['create_network']=='false'
    assert cfg['aws']['subnet_id']=='subnet-123abc'
    from demo_contract import validate_config
    validate_config(cfg)
    cfg['aws']['create_network']='true'
    with pytest.raises(ValueError,match='Managed network'):
        validate_config(cfg)


def test_security_group_without_subnet_is_rejected(monkeypatch):
    monkeypatch.setattr(launcher,'aws',lambda *args:{'Account':'123456789012'})
    env=aws_launcher_env();env['AWS_SECURITY_GROUP_ID']='sg-123abc'
    with pytest.raises(ValueError,match='requires AWS_SUBNET_ID'):
        launcher.configuration(env,{'owner_id':'12345678-1234-1234-1234-123456789012'})


@pytest.mark.parametrize('count,image,expected_error',[
    (0,'','missing'),
    (0,'ghcr.io/example/demo-ee@sha256:'+'a'*64,None),
    (1,'',None),
    (1,'ghcr.io/example/different:tag','another image'),
    (2,'','Multiple execution environments'),
])
def test_execution_environment_preflight(monkeypatch,count,image,expected_error):
    cfg={'aap':{'host':'https://aap.example.com','api_prefix':'/api/controller/',
                'execution_environment':'frontdoor-demo-ee','execution_environment_image':image}}
    calls=[]
    def fake_api(*args,**kwargs):
        calls.append((args,kwargs))
        return {'count':count,'results':[{'image':'ghcr.io/example/demo:tag'}]*count}
    monkeypatch.setattr(launcher,'api',fake_api)
    env={'CONTROLLER_USERNAME':'admin','CONTROLLER_PASSWORD':'test-password'}
    if expected_error:
        with pytest.raises(ValueError,match=expected_error):launcher.check_execution_environment(cfg,env)
    else:launcher.check_execution_environment(cfg,env)
    assert len(calls)==1
    assert '/execution_environments/?name=frontdoor-demo-ee' in calls[0][0][1]
    assert calls[0][1]['basic']==('admin','test-password')


def test_missing_execution_environment_stops_before_tfe_or_bootstrap(monkeypatch,tmp_path):
    from types import SimpleNamespace
    cfg={'aap':{'host':'https://aap.example.com','api_prefix':'/api/controller/',
                'execution_environment':'missing-ee'}}
    calls=[]
    def fake_api(origin,path,*args,**kwargs):
        calls.append(origin+path)
        if 'execution_environments' in path:return {'count':0,'results':[]}
        return {}
    monkeypatch.setattr(launcher,'api',fake_api)
    def no_subprocess(*args,**kwargs):raise AssertionError('Bootstrap must not run')
    monkeypatch.setattr(launcher.subprocess,'run',no_subprocess)
    with pytest.raises(ValueError,match='missing'):
        launcher.execute(SimpleNamespace(teardown=False),{'CONTROLLER_OAUTH_TOKEN':'test'},cfg,tmp_path,{})
    assert len(calls)==2
    assert all(url.startswith('https://aap.example.com/') for url in calls)


@pytest.mark.parametrize('remote',['git@github.com:example/demo.git','ssh://git@github.com/example/demo.git'])
def test_inferred_github_ssh_origin_uses_https_for_aap(monkeypatch,tmp_path,remote):
    from types import SimpleNamespace
    def fake_run(command,**kwargs):
        args=command[1:]
        output=remote if args==['remote','get-url','origin'] else ('a'*40 if args==['rev-parse','HEAD'] else '')
        return SimpleNamespace(returncode=0,stdout=output)
    monkeypatch.setattr(launcher.subprocess,'run',fake_run)
    assert launcher.source_settings({},tmp_path)==('https://github.com/example/demo.git','a'*40)
    assert launcher.source_settings({'AAP_SCM_CREDENTIAL':'existing-ssh-key'},tmp_path)[0]==remote
    assert launcher.source_settings({'DEMO_SCM_URL':remote,'DEMO_SCM_REVISION':'a'*40},tmp_path)[0]==remote


@pytest.mark.parametrize('requested,expected',[('', 'us-east-1a'), ('us-east-1b','us-east-1b'), ('us-east-1e',None)])
def test_zone_selection_excludes_unsupported_or_disabled_zones(monkeypatch,requested,expected):
    def fake_aws(env,*args):
        if args[1]=='describe-instance-type-offerings':
            return {'InstanceTypeOfferings':[{'Location':z} for z in ['us-east-1c','us-east-1b','us-east-1a']]}
        return {'AvailabilityZones':[{'ZoneName':z,'State':'available'} for z in ['us-east-1e','us-east-1b','us-east-1a']]}
    monkeypatch.setattr(launcher,'aws',fake_aws)
    if expected:
        assert launcher.select_availability_zone({'AWS_REGION':'us-east-1'},'t3.micro',requested)==expected
    else:
        with pytest.raises(ValueError,match='not offered'):
            launcher.select_availability_zone({'AWS_REGION':'us-east-1'},'t3.micro',requested)
