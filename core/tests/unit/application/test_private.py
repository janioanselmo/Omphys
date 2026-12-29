"""The folders of a computer taken out of a text, whatever system wrote them."""

from __future__ import annotations

import pytest

from omphys.interfaces.private import Private


def test_no_folder_of_the_user_is_told() -> None:
    private = Private([r"F:\My Clients\Ana & Co\part", "/home/ana/models"])
    assert private(r"cannot read F:\My Clients\Ana & Co\part\mesh.msh: gone") == (
        "cannot read mesh.msh: gone"
    )
    assert private("in /mnt/f/My Clients/Ana & Co/part/a.csv, line 3") == "in a.csv, line 3"
    assert private("C:/Users/ana/x.vtu is missing") == "x.vtu is missing"
    assert private("/home/bob/other/y.vtu") == "y.vtu"
    assert private("rho c_p |u| h / 2k, W/m, 1/2") == "rho c_p |u| h / 2k, W/m, 1/2"


@pytest.mark.parametrize(
    ("text", "told"),
    [
        ("read F:/Meus Clientes/Cliente Secreto/peca.step now", "read peca.step now"),
        (r"read 'F:\Meus Clientes\Cliente Secreto\a b.step' now", "read 'a b.step' now"),
        (
            r'cannot read "C:\\Users\\Ana Conceição\\peça.msh": gone',
            'cannot read "peça.msh": gone',
        ),
        ("read /mnt/f/Meus Clientes/Cliente Secreto/peca.step now", "read peca.step now"),
        (r"read \\servidor\Cliente Secreto\peca.step, line 3", "read peca.step, line 3"),
        ("read //servidor/Cliente Secreto/peca.step", "read peca.step"),
        ("cannot write in /home/fulano", "cannot write in …"),
        ("cannot write in C:/Users/Fulano", "cannot write in …"),
        ("cannot write in 'C:/Users/Fulano da Silva': full", "cannot write in '…': full"),
        ("cannot write in C:/Users/Fulano da Silva: full", "cannot write in …"),
        ("cannot write in C:/Users/Fulano da Silva/", "cannot write in …"),
        ("in C:/Users/fulano.silva", "in …"),
        ("in '/home/fulano.silva' and \"/home/ana\"", "in '…' and \"…\""),
        ("read 'C:/Users/D'Avila/Secreto/x.csv' now", "read 'x.csv' now"),
        ("from F:/Meus Clientes/Um/a.step to /home/fulano/b.msh", "from b.msh"),
        (r"read \\wsl.localhost\Ubuntu\home\fulano\a b\peca.step", "read peca.step"),
        (r"read \\wsl$\Ubuntu\home\fulano", "read …"),
        (r"cannot write in \\servidor\Cliente Secreto", "cannot write in …"),
        ("read ~/Cliente Secreto/x.csv", "read x.csv"),
        (r"read %USERPROFILE%\Cliente Secreto\x.csv", "read x.csv"),
        ("read ../Cliente Secreto/x.csv", "read x.csv"),
        ("read Cliente Secreto/x.csv", "x.csv"),
        ("file:///C:/Cliente Secreto/x.csv", "x.csv"),
        ("mesh=F:/Cliente Secreto (1)/x.msh)", "mesh=x.msh)"),
        ("one\nF:/Cliente Secreto/x.msh\nthree", "one\nx.msh\nthree"),
        ("rho c_p |u| h / 2k, W/m, 1/2", "rho c_p |u| h / 2k, W/m, 1/2"),
        ("rho*g*beta*(T - T0)/(2.5*mu), 5 kg/m/s", "rho*g*beta*(T - T0)/(2.5*mu), 5 kg/m/s"),
        ("https://site.org/home/a/table.html, p. 2", "https://site.org/home/a/table.html, p. 2"),
    ],
)
def test_a_path_leaves_no_folder_even_with_spaces(text: str, told: str) -> None:
    for private in (Private(), Private(["F:/Meus Clientes/C", "C:/Users/Fulano"])):
        assert private(text) == told
        assert not private.doubtful(told)


def test_a_folder_beside_a_known_one_is_not_cut_in_the_middle() -> None:
    private = Private(["F:/Meus Programas/M"])
    assert private("read F:/Meus Programas/Marcia Silva/x.step") == "read x.step"
    assert private("read F:/Meus Programas/M Silva/x.step") == "read x.step"
