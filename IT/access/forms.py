from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth import get_user_model

User=get_user_model

class UserPasswordChangeForm(PasswordChangeForm):
    """
    Inherits all the heavy lifting (validation, saving) from Django's built-in form.
    We are just intercepting it to add nice CSS classes for styling.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Loop through the form fields and add a CSS class (like Bootstrap's 'form-control')
        for field in self.fields:
            self.fields[field].widget.attrs.update({'class': 'form-control'})