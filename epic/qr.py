"""QR codes as a matrix of booleans, for drawing on the round screen.

Uses python3-qrcode (installed by install.sh); without it there is no QR
code and the screen shows the text only."""


def qr_matrix(data, border=2):
    """List of rows of bools (True = dark), or None without python3-qrcode."""
    try:
        import qrcode
    except ImportError:
        return None
    q = qrcode.QRCode(border=border, error_correction=qrcode.constants.ERROR_CORRECT_L)
    q.add_data(data)
    q.make(fit=True)
    return q.get_matrix()
