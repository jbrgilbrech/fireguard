from unittest.mock import MagicMock, patch

from fireguard.node_deployer import NodeDeployer


@patch("fireguard.node_deployer.paramiko")
def test_test_connection_success(mock_paramiko):
    mock_client = MagicMock()
    mock_paramiko.SSHClient.return_value = mock_client
    mock_paramiko.AutoAddPolicy.return_value = "policy"

    stdin, stdout, stderr = MagicMock(), MagicMock(), MagicMock()
    stdout.read.return_value = b"root\n"
    stderr.read.return_value = b""
    stdout.channel.recv_exit_status.return_value = 0
    mock_client.exec_command.return_value = (stdin, stdout, stderr)

    deployer = NodeDeployer("1.2.3.4", "root", ssh_password="pass")
    assert deployer.test_connection() is True


@patch("fireguard.node_deployer.paramiko")
def test_test_connection_failure(mock_paramiko):
    mock_client = MagicMock()
    mock_paramiko.SSHClient.return_value = mock_client
    mock_client.connect.side_effect = Exception("Connection refused")

    deployer = NodeDeployer("1.2.3.4", "root", ssh_password="pass")
    assert deployer.test_connection() is False


@patch("fireguard.node_deployer.paramiko")
def test_deploy_runs_commands(mock_paramiko):
    mock_client = MagicMock()
    mock_paramiko.SSHClient.return_value = mock_client
    mock_paramiko.AutoAddPolicy.return_value = "policy"

    def make_exec(output):
        stdin, stdout, stderr = MagicMock(), MagicMock(), MagicMock()
        stdout.read.return_value = output.encode()
        stderr.read.return_value = b""
        stdout.channel.recv_exit_status.return_value = 0
        return stdin, stdout, stderr

    responses = [
        make_exec("ubuntu\n"),  # distro detect
        make_exec(""),  # apt install
        make_exec(""),  # sysctl write
        make_exec(""),  # sysctl apply
    ]
    call_count = [0]

    def side_effect(*args, **kwargs):
        idx = min(call_count[0], len(responses) - 1)
        call_count[0] += 1
        return responses[idx]

    mock_client.exec_command.side_effect = side_effect

    mock_sftp = MagicMock()
    mock_client.open_sftp.return_value = mock_sftp
    mock_sftp.file.return_value.__enter__ = MagicMock()
    mock_sftp.file.return_value.__exit__ = MagicMock()

    # After sftp, more commands
    additional = [
        make_exec(""),  # mv config
        make_exec(""),  # chmod
        make_exec(""),  # wg-quick up
        make_exec(""),  # systemctl enable
        make_exec("PUBKEY123"),  # wg show public-key
    ]
    responses.extend(additional)

    deployer = NodeDeployer("1.2.3.4", "root", ssh_password="pass")
    result = deployer.deploy("[Interface]\nPrivateKey=test", "test-node")
    assert result["public_key"] == "PUBKEY123"
