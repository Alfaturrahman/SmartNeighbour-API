from .models import RT, RTStaff


def household_rt(user):
    try:
        if user.role == 'rt':
            return user.rt_profile
        if user.role == 'staff' and user.staff_profile.position == 'sekretaris':
            return user.staff_profile.rt
    except (RT.DoesNotExist, RTStaff.DoesNotExist):
        pass
    return None
