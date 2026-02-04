from flask import Flask, render_template, request, redirect
from datetime import datetime, timedelta
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash


app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///lace_fi.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = 'hello'
db = SQLAlchemy(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login' # Where to send them if they aren't logged in

# --- MODEL 1: THE MANAGER (The Boss) ---
class Manager(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(150), nullable=False)

    # NEW FIELDS FOR PORTFOLIO LOGIC
    # default=2000.0 matches your Portfolio class default
    monthly_investment = db.Column(db.Float, default=2000.0) 
    # Track when they started to calculate 'months' automatically
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # Relationship: Manager has many Hostels
    hostels = db.relationship('Hostel', backref='manager', lazy=True)
   
# --- MODEL 2: THE HOSTEL (New!) ---
class Hostel(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    manager_id = db.Column(db.Integer, db.ForeignKey('manager.id'), nullable=False)
    
    # Relationship: Hostel has many Subscribers
    subscribers = db.relationship('Subscriber', backref='hostel', lazy=True)

# --- MODEL 2: THE SUBSCRIBER (The Client) ---
class Subscriber(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20), nullable=True)
    
    # Subscription Details
    # Use date (not datetime) for start/end so we can count 30-day periods easily
    start_date = db.Column(db.Date, nullable=False, default=lambda: datetime.utcnow().date())
    end_date = db.Column(db.Date, nullable=False)
    amount_paid = db.Column(db.Float, nullable=False)
    lifetime_revenue = db.Column(db.Float, default=0.0)
    current_month_revenue = db.Column(db.Float, default=0.0)


    # LINK: Subscriber now belongs to a HOSTEL, not just a manager
    hostel_id = db.Column(db.Integer, db.ForeignKey('hostel.id'), nullable=False)
    
    
    def __repr__(self):
        return f'<Subscriber {self.name}>'
    

@app.context_processor
def inject_hostels():
    if current_user.is_authenticated:
        # This makes 'my_hostels' available in EVERY HTML template automatically
        hostels = Hostel.query.filter_by(manager_id=current_user.id).all()
        return dict(my_hostels=hostels)
    return dict(my_hostels=[])

@login_manager.user_loader
def load_user(user_id):
    return Manager.query.get(int(user_id))
   

with app.app_context():
    db.create_all()
    print("Database created successfully.")    


# --- AUTH ROUTES ---

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        # Security: Hash the password so it's not plain text
        hashed_password = generate_password_hash(password, method='pbkdf2:sha256')
        
        new_manager = Manager(username=username, password=hashed_password)
        
        try:
            db.session.add(new_manager)
            db.session.commit()
            login_user(new_manager)
            return redirect('/')
        except:
            return "Username already exists!"
            
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        user = Manager.query.filter_by(username=username).first()
        
        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect('/')
        else:
            return "Login Failed. Check username or password."
            
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect('/login')    

# --- THE ROUTES ---


# Make sure you have this import at the top of app.py

@app.route('/')
@login_required
def home():
    # Check if Manager has ANY hostels
    first_hostel = Hostel.query.filter_by(manager_id=current_user.id).first()
    
    if not first_hostel:
        # Case 1: No Hostels -> Go to Welcome Page
        return render_template('welcome.html')
    else:
        # Case 2: Has Hostels -> Go to Dashboard of the first hostel
        return redirect(f'/hostel/{first_hostel.id}')
@app.route('/hostel/<int:hostel_id>')
@login_required
def hostel_dashboard(hostel_id):
    # 1. Fetch all users for this specific hostel
    hostel=Hostel.query.filter_by(id=hostel_id, manager_id=current_user.id).first_or_404()
    all_users = Subscriber.query.filter_by(hostel_id=hostel_id).all()
    
    # 2. Calculate the finances (Income & Profit)
   # total_income = sum(user.lifetime_revenue or 0.0 for user in all_users)
    total_income = sum((user.current_month_revenue or 0.0) for user in all_users)
    break_even_point= current_user.monthly_investment

    if total_income > break_even_point:
        net_profit= total_income - break_even_point
    else:
        net_profit=0.0    
  
    
    # 3. GET TODAY'S DATE (This is the missing piece!)
    current_date = datetime.now().date()
    
    # 4. Send EVERYTHING to the HTML
    return render_template('dashboard.html', 
                           users=all_users, 
                           income=round(total_income, 2),                           
                           profit=round(net_profit, 2),
                           target=break_even_point,                          
                           today=current_date,
                           current_hostel=hostel) 





@app.route('/add_user/<int:hostel_id>', methods=['GET', 'POST'])
@login_required
def add_user(hostel_id):
    hostel = Hostel.query.filter_by(id=hostel_id, manager_id=current_user.id).first_or_404()
    if request.method == 'POST':
        # Get data from form
        name = request.form['name']
        phone = request.form['phone']
        amount = float(request.form['amount'])
        duration_days = int(request.form['days']) # e.g., 30 days
        
        # LOGIC: Calculate End Date automatically
        # Use date objects to match the model's Date type
        start_dt = datetime.now()
        end_dt = start_dt + timedelta(days=duration_days)
        
        # LOGIC: Estimate cost (e.g., assume 20% of amount is maintenance cost)
        # You can make this manual input later
        
        
        new_user = Subscriber(
            name=name,
            phone=phone,
            start_date=start_dt,
            end_date=end_dt,
            amount_paid=amount,
            lifetime_revenue=amount,
            current_month_revenue=amount,                    
            hostel_id=hostel.id,
        )
        
        try:
            db.session.add(new_user)
            db.session.commit()
            return redirect(f'/hostel/{hostel.id}')
        except Exception as e:
           # db.session.rollback()
            return f"There was an issue adding the user: {e}"

    return render_template('add_user.html',hostel=hostel)
    



@app.route('/delete/<int:id>')
@login_required
def delete_user(id):
    # 1. Find the user by their ID
    user_to_delete = Subscriber.query.get_or_404(id)
    return_hostel_id = user_to_delete.hostel_id
    
    try:
        # 2. Delete them
        db.session.delete(user_to_delete)
        db.session.commit()
        
        # 3. Go back to the dashboard
        return redirect(f'/hostel/{return_hostel_id}')
    except:
        return "Whoops! There was a problem deleting that user."
    

@app.route('/update/<int:id>', methods=['GET', 'POST'])
@login_required
def update_user(id):
    user_to_update = Subscriber.query.get_or_404(id)

    if request.method == 'POST':
        # 1. Update basic info (in case they changed name/phone)
        user_to_update.name = request.form['name']
        
        # 2. Update Financials (ADD the new money they paid for renewal to existing total)
        new_amount = float(request.form['amount'])
        user_to_update.amount_paid = new_amount  # ADD instead of REPLACE
        current_lifetime = user_to_update.lifetime_revenue or 0.0
        user_to_update.lifetime_revenue = current_lifetime + new_amount  # ADD to lifetime revenue
        user_to_update.current_month_revenue = (user_to_update.current_month_revenue or 0) + new_amount  # ADD to current month revenue
       
        
        # 3. RENEWAL LOGIC: Calculate new dates
        # When renewing, the Start Date becomes "Today" (date object)
        duration_days = int(request.form['days'])

        user_to_update.start_date = datetime.now().date()
        user_to_update.end_date = datetime.now().date() + timedelta(days=duration_days)

        try:
            db.session.commit() # Save changes
            return redirect('/')
        except:
            return "There was a problem updating the subscription."

    # If it's a GET request, show the form with current data
    return render_template('edit_user.html', user=user_to_update)   

@app.route('/reset_month', methods=['POST']) # POST for security
@login_required
def reset_month():
    # 1. Get all subscribers for this manager
    all_users = Subscriber.query.join(Hostel).filter(Hostel.manager_id == current_user.id).all()
    
    # 2. Set their 'current_month_revenue' to 0
    for sub in all_users:
        sub.current_month_revenue = 0.0
        
    try:
        db.session.commit()
        return redirect('/')
    except:
        return "Error resetting the month."

@app.route('/add_hostel', methods=['GET', 'POST'])
@login_required
def add_hostel():
    if request.method == 'POST':
        name = request.form['name']
        new_hostel = Hostel(name=name, manager_id=current_user.id)
        db.session.add(new_hostel)
        db.session.commit()
        return redirect(f'/hostel/{new_hostel.id}') # Go straight to new hostel
        
    return render_template('add_hostel.html')

if __name__ == '__main__':
    app.run(debug=True)