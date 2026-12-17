"""Gateway edits preserve the existing owner account and unrelated site settings."""
import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('beta_accounts',Path(__file__).resolve().parents[1]/'tools/beta_accounts.py')
accounts=importlib.util.module_from_spec(spec);spec.loader.exec_module(accounts)
HASH='$2a$14$'+'a'*53
SITE='''book.knotera.cn {
 import security_headers
 redir / /course-library-v2/index.html 308

 basic_auth {
  owner ORIGINAL_OWNER_HASH
 }

 reverse_proxy host.docker.internal:8766 {
  header_up Tailscale-User-Login original-owner-identity
 }
 log {
  output stdout
 }
}
'''


def test_auth_routing_preserves_owner():
    result=accounts.add_account(SITE,'friend',HASH,'host.docker.internal:8870','friend-secret')
    assert result.count('owner ORIGINAL_OWNER_HASH')==1
    assert 'friend '+HASH in result
    assert '{http.auth.user.id} == "friend"' in result
    assert 'header_up Tailscale-User-Login friend-secret' in result
    assert 'header_up Tailscale-User-Login original-owner-identity' in result
    assert 'reverse_proxy host.docker.internal:8766' in result
    assert 'import security_headers' in result and 'redir / /course-library-v2/index.html 308' in result
    with pytest.raises(ValueError):accounts.add_account(result,'another',HASH,'host.docker.internal:8871','another-secret')


def test_block_parser_handles_blank_lines_and_rejects_ambiguity():
    a,b=accounts.block_span(SITE,r'^\s*basic_auth\s*\{')
    assert 'owner ORIGINAL_OWNER_HASH' in SITE[a:b]
    assert 'reverse_proxy' not in SITE[a:b]
    with pytest.raises(ValueError):accounts.block_span(SITE+SITE,r'^book\.knotera\.cn\s*\{')
    with pytest.raises(ValueError):accounts.add_account(SITE,'owner',HASH,'host.docker.internal:8870','secret')
