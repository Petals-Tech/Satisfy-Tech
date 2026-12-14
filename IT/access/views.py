from django.shortcuts import render, redirect
from django.urls import reverse
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, get_user_model, update_session_auth_hash
from django.views.decorators.csrf import ensure_csrf_cookie
from .forms import *
from app.models import *
from django.contrib.auth.decorators import login_required

# Create your views here.

User = get_user_model()

def csrf_failure(request, reason=""):
    return render(request, 'errors/403_csrf.html', status=403)

#<!-- ======================= LOGIN ================== -->
@ensure_csrf_cookie
def login_user(request):
    # 1. Safely grab the 'next' parameter without risking a KeyError
    next_url = request.GET.get('next', '')

    # 2. Use standard Django convention to check for a form submission
    if request.method == 'POST':
        
        # Extract credentials safely
        username = request.POST.get('username')
        password = request.POST.get('password')

        # Attempt to authenticate the user
        user = authenticate(request, username=username, password=password)

        # 3. Validate user exists and account is active
        if user is not None and user.is_active:
            login(request, user)
            
            # 4. Dynamic Redirect: Send them to their intended page, or default to dashboard
            if next_url:
                return redirect(next_url)
            else:
                return redirect("inventory:inventory_store_list")
        
        # 5. Handle failed authentication
        else:
            messages.warning(request, 'Invalid username or password. Please try again.')
            return redirect('login')

    # Render the login form for GET requests (first-time visits)
    return render(request, 'pages/login.html')
    
#<!-- ======================= LOGOUT ================== -->
def logout_user(request):
    logout(request)
    messages.success(request, 'Active session ended...')
    return redirect ('login')

#<!-- ======================= CHANGE PASSWORD ================== -->
# Protect this view so only logged-in users can access it
@login_required 
def change_password(request):
    if request.method == 'POST':
        form = UserPasswordChangeForm(request.user, request.POST)
        
        if form.is_valid():
            # Save the new password
            user = form.save()
            
            # 2. Explicitly log the user out to end their active session
            logout(request)
            
            # 3. Add the exact messages shown in your image
            messages.success(request, 'Your password was successfully updated!')
            messages.success(request, 'Active session ended...')
            
            # 4. Redirect them to the login page
            return redirect('login')
        else:
            # The form will automatically display the specific errors (e.g., "Passwords don't match")
            messages.warning(request, 'Please correct the errors below.')
    else:
        form = UserPasswordChangeForm(request.user)
        
    context = {'form': form}
    return render(request, 'pages/change_password.html', context)


