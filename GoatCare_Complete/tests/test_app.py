"""Integration tests; run with: python -m unittest discover -s tests -v"""
import os, tempfile, unittest
from datetime import date, timedelta

class GoatCareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        os.environ['GOATCARE_DATABASE']=os.path.join(cls.tmp.name,'test.db')
        os.environ['SECRET_KEY']='test-only-secret-key-not-for-production'
        import app as goatcare
        cls.app_module=goatcare
        goatcare.app.config.update(TESTING=True,WTF_CSRF_ENABLED=False)
        cls.client=goatcare.app.test_client()
        # Use real form CSRF flow to keep the app's custom protection active.
        cls.csrf=cls._csrf_token()
        cls._register_login('farmer1','farmer1@example.test')
    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()
    @classmethod
    def _csrf_token(cls):
        response=cls.client.get('/register')
        import re
        match=re.search(rb'name="csrf_token" value="([^"]+)"',response.data)
        return match.group(1).decode() if match else None
    @classmethod
    def _register_login(cls,username,email):
        token=cls._csrf_token()
        r=cls.client.post('/register',data={'csrf_token':token,'full_name':'Test Farmer','farm_name':'Test Farm','username':username,'email':email,'password':'StrongPass123','confirm_password':'StrongPass123'},follow_redirects=True)
        assert r.status_code==200
        token=cls._csrf_token()
        cls.client.post('/login',data={'csrf_token':token,'identifier':username,'password':'StrongPass123'},follow_redirects=True)
    def token(self):
        import re
        r=self.client.get('/dashboard');m=re.search(rb'name="csrf_token" value="([^"]+)"',r.data)
        return m.group(1).decode() if m else ''
    def query(self,sql,args=()):
        with self.app_module.app.app_context():
            return self.app_module.get_db().execute(sql,args).fetchall()
    def post(self,url,data):
        data=dict(data);data['csrf_token']=self.token();return self.client.post(url,data=data,follow_redirects=True)
    def add_goat(self,name='Daisy'):
        r=self.post('/goats/add',{'name':name,'breed':'Beetal','gender':'Female','date_of_birth':'2024-01-01','weight':'25','health_status':'Healthy'})
        self.assertEqual(r.status_code,200)
        return self.query('SELECT id,goat_code FROM goats WHERE name=? ORDER BY id DESC',(name,))[0]
    def test_auth_protection_and_csrf(self):
        c=self.app_module.app.test_client();self.assertEqual(c.get('/dashboard').status_code,302)
        self.assertEqual(c.post('/logout').status_code,400)
        self.assertEqual(self.client.get('/dashboard').status_code,200)
    def test_goat_crud_and_validation(self):
        g=self.add_goat();self.assertEqual(g['goat_code'],'G-0001')
        self.assertEqual(self.client.get(f"/goats/{g['id']}").status_code,200)
        bad=self.post('/goats/add',{'name':'','breed':'','gender':'X','health_status':'Healthy'})
        self.assertEqual(bad.status_code,200)
        self.assertEqual(self.query('SELECT COUNT(*) FROM goats')[0][0],1)
        edit=self.post(f"/goats/{g['id']}/edit",{'name':'Daisy Updated','breed':'Boer','gender':'Female','health_status':'Healthy'})
        self.assertEqual(edit.status_code,200)
        self.assertEqual(self.query('SELECT name FROM goats WHERE id=?',(g['id'],))[0][0],'Daisy Updated')
    def test_treatment_crud_and_reminders(self):
        g=self.query('SELECT id FROM goats LIMIT 1')[0]
        due=(date.today()+timedelta(days=3)).isoformat()
        r=self.post('/deworming/add',{'goat_id':str(g['id']),'medicine_name':'Vet-approved treatment','treatment_date':date.today().isoformat(),'next_due_date':due,'dosage':'As directed by vet'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.query('SELECT COUNT(*) FROM deworming_records')[0][0],1)
        self.assertEqual(self.client.get('/reminders').status_code,200)
        self.assertEqual(self.client.get('/deworming').status_code,200)
        with self.app_module.app.app_context(): rid=self.app_module.get_db().execute('SELECT id FROM deworming_records').fetchone()['id']
        self.assertEqual(self.client.get(f'/deworming/{rid}/edit').status_code,200)
        edited=self.post(f'/deworming/{rid}/edit',{'goat_id':str(g['id']),'medicine_name':'Edited medicine','treatment_date':date.today().isoformat(),'next_due_date':due,'dosage':'Vet label'})
        self.assertEqual(edited.status_code,200)
        self.assertEqual(self.query('SELECT medicine_name FROM deworming_records WHERE id=?',(rid,))[0][0],'Edited medicine')
        done=self.post(f'/deworming/{rid}/complete',{})
        self.assertEqual(done.status_code,200)
        self.assertEqual(self.query('SELECT completed FROM deworming_records WHERE id=?',(rid,))[0][0],1)
        self.__class__.deworming_id=rid
        self.assertEqual(self.app_module.treatment_status(date.today().isoformat()),'Due today')
        self.assertEqual(self.app_module.treatment_status((date.today()-timedelta(days=1)).isoformat()),'Overdue')
        self.assertEqual(self.app_module.treatment_status(due),'Upcoming')
    def test_vaccination_and_user_isolation(self):
        g=self.query('SELECT id FROM goats LIMIT 1')[0]
        r=self.post('/vaccinations/add',{'goat_id':str(g['id']),'vaccine_name':'Test vaccine','vaccination_date':date.today().isoformat(),'next_due_date':(date.today()+timedelta(days=365)).isoformat(),'batch_number':'B-1'})
        self.assertEqual(r.status_code,200)
        with self.app_module.app.app_context(): vxid=self.app_module.get_db().execute('SELECT id FROM vaccination_records').fetchone()['id']
        self.assertEqual(self.client.get(f'/vaccinations/{vxid}/edit').status_code,200)
        self.__class__.vaccination_id=vxid
        # Create a second account in a separate client; foreign records must not be visible.
        c=self.app_module.app.test_client();import re
        page=c.get('/register');token=re.search(rb'name="csrf_token" value="([^"]+)"',page.data).group(1).decode()
        c.post('/register',data={'csrf_token':token,'full_name':'Other Farmer','username':'farmer2','email':'farmer2@example.test','password':'StrongPass123','confirm_password':'StrongPass123'})
        page=c.get('/login');token=re.search(rb'name="csrf_token" value="([^"]+)"',page.data).group(1).decode();c.post('/login',data={'csrf_token':token,'identifier':'farmer2','password':'StrongPass123'})
        self.assertEqual(c.get('/goats').status_code,200);self.assertNotIn(b'Daisy Updated',c.get('/goats').data)
        self.assertEqual(c.get(f"/goats/{g['id']}").status_code,404)
        self.assertEqual(c.get('/vaccinations').status_code,200)
        if hasattr(self.__class__,'deworming_id'):
            self.assertEqual(c.get(f"/deworming/{self.__class__.deworming_id}/edit").status_code,404)
        if hasattr(self.__class__,'invoice_id'):
            self.assertEqual(c.get(f"/invoices/{self.__class__.invoice_id}").status_code,404)
        if hasattr(self.__class__,'vaccination_id'):
            self.assertEqual(c.get(f"/vaccinations/{self.__class__.vaccination_id}/edit").status_code,404)
        if hasattr(self.__class__,'deworming_id'):
            self.assertEqual(self.post(f"/deworming/{self.__class__.deworming_id}/delete",{}).status_code,200)
        if hasattr(self.__class__,'vaccination_id'):
            self.assertEqual(self.post(f"/vaccinations/{self.__class__.vaccination_id}/delete",{}).status_code,200)
        if hasattr(self.__class__,'invoice_id'):
            self.assertEqual(self.post(f"/invoices/{self.__class__.invoice_id}/delete",{}).status_code,200)
    def test_invoice_calculations_and_pdf(self):
        data={'customer_name':'Customer A','invoice_date':date.today().isoformat(),'description[]':['Hay','Feed'],'quantity[]':['2','3'],'unit_price[]':['100','50'],'discount':'10','gst_percent':'5','payment_status':'Partially Paid','amount_paid':'100'}
        r=self.post('/invoices/add',data);self.assertEqual(r.status_code,200)
        inv=self.query('SELECT * FROM invoices')[0];self.assertEqual(inv['subtotal'],350.0);self.assertEqual(inv['grand_total'],357.0);self.assertEqual(inv['payment_status'],'Partially Paid')
        self.__class__.invoice_id=inv['id']
        detail=self.client.get(f"/invoices/{inv['id']}");self.assertEqual(detail.status_code,200)
        self.assertEqual(self.client.get(f"/invoices/{inv['id']}/edit").status_code,200)
        edit_data={'customer_name':'Customer A Updated','invoice_date':date.today().isoformat(),'description[]':['Hay'],'quantity[]':['1'],'unit_price[]':['200'],'discount':'0','gst_percent':'0','payment_status':'Unpaid','amount_paid':'0'}
        self.assertEqual(self.post(f"/invoices/{inv['id']}/edit",edit_data).status_code,200)
        inv=self.query('SELECT * FROM invoices WHERE id=?',(inv['id'],))[0]
        self.assertEqual(inv['customer_name'],'Customer A Updated')
        self.assertEqual(inv['grand_total'],200.0)
        import importlib.util
        if importlib.util.find_spec('reportlab') is not None:
            pdf=self.client.get(f"/invoices/{inv['id']}/pdf");self.assertEqual(pdf.status_code,200);self.assertEqual(pdf.mimetype,'application/pdf')
        else:
            pdf=self.client.get(f"/invoices/{inv['id']}/pdf");self.assertEqual(pdf.status_code,302)
        self.assertEqual(self.query('SELECT COUNT(*) FROM invoices')[0][0],1)
    def test_all_module_pages_render(self):
        for path in ['/dashboard','/goats','/goats/add','/deworming','/deworming/add',
                     '/vaccinations','/vaccinations/add','/reminders','/invoices',
                     '/invoices/add','/reports','/settings']:
            with self.subTest(path=path):
                response=self.client.get(path)
                self.assertEqual(response.status_code,200, response.data[:500])
    def test_dashboard_reports_settings_and_persistence(self):
        self.assertEqual(self.client.get('/dashboard').status_code,200)
        self.assertEqual(self.client.get('/reports').status_code,200)
        self.assertEqual(self.client.get('/settings').status_code,200)
        r=self.post('/settings',{'full_name':'Test Farmer','farm_name':'Updated Farm','gst_enabled':'on','gst_percent':'5'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.query('SELECT gst_percent FROM user_settings')[0][0],5.0)

if __name__=='__main__':unittest.main()
