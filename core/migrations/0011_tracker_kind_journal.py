from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0010_dashboard_versions'),
    ]

    operations = [
        migrations.AlterField(
            model_name='tracker',
            name='kind',
            field=models.CharField(choices=[('topic', 'topic'), ('country_risk', 'country_risk'), ('stock', 'stock'), ('practice', 'practice'), ('campaign', 'campaign'), ('journal', 'journal')], help_text='Selects the payload schema, the collect prompt and the default view.', max_length=30),
        ),
    ]
